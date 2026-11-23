"""GitLab Integration Agent: deterministic branch / commit / MR operations through dedicated service
methods (no LLM, no shell). All calls use the *initiating user's* OAuth token. Write operations check
whether they already happened before acting, so a retried workflow step never duplicates work."""

import fnmatch
import re
import unicodedata

from app.core.exceptions import AuthorizationError, ConflictError, NotFoundError
from app.modules.gitlab.client import GitLabClient
from app.modules.repository_intelligence.workspace import FileChange

MAX_BRANCH_ATTEMPTS = 5


def slugify(text: str, max_len: int = 48) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].rstrip("-") or "task"


def branch_name(prefix: str, issue_iid: int | None, title: str) -> str:
    stem = f"{issue_iid}-{slugify(title)}" if issue_iid else slugify(title)
    return f"{prefix}{stem}"


def is_protected(branch: str, *, default_branch: str | None, policy_patterns: list[str],
                 gitlab_protected: list[str]) -> bool:
    if default_branch and branch == default_branch:
        return True
    return any(fnmatch.fnmatch(branch, p) for p in list(policy_patterns) + list(gitlab_protected))


async def create_working_branch(gl: GitLabClient, project_id: int, *, desired: str, base_sha: str,
                                existing: str | None, default_branch: str | None,
                                policy_patterns: list[str]) -> tuple[str, bool]:
    """Returns (branch, created). Reuses the task's own branch on retries; avoids foreign branches."""
    protected = [b["name"] for b in await gl.list_protected_branches(project_id)]
    if existing:
        if is_protected(existing, default_branch=default_branch, policy_patterns=policy_patterns,
                        gitlab_protected=protected):
            raise AuthorizationError(f"Refusing to use protected branch '{existing}'.", code="protected_branch")
        if await gl.get_branch(project_id, existing) is not None:
            return existing, False
    for attempt in range(MAX_BRANCH_ATTEMPTS):
        name = desired if attempt == 0 else f"{desired}-{attempt + 1}"
        if is_protected(name, default_branch=default_branch, policy_patterns=policy_patterns,
                        gitlab_protected=protected):
            raise AuthorizationError(f"Branch name '{name}' matches a protected branch pattern.",
                                     code="protected_branch")
        found = await gl.get_branch(project_id, name)
        if found is None:
            await gl.create_branch(project_id, name, base_sha)
            return name, True
        if (found.get("commit") or {}).get("id") == base_sha:
            return name, False  # an identical branch (e.g. created by an interrupted previous attempt)
    raise ConflictError("Could not find a free branch name; please clean up old AI branches.",
                        code="branch_conflict")


def commit_actions(changes: list[FileChange]) -> list[dict]:
    actions = []
    for c in changes:
        if c.change_type == "deleted":
            actions.append({"action": "delete", "file_path": c.path})
        else:
            actions.append({"action": "create" if c.change_type == "added" else "update", "file_path": c.path,
                            "content": c.new or "", "encoding": "text"})
    return actions


async def commit_changes(gl: GitLabClient, project_id: int, *, branch: str, changes: list[FileChange],
                         message: str, marker: str, protected_check) -> str:
    protected_check(branch)
    head = await gl.get_branch(project_id, branch)
    if head is None:
        raise NotFoundError(f"Working branch '{branch}' no longer exists.", code="branch_missing")
    head_commit = head.get("commit") or {}
    if marker in (head_commit.get("message") or ""):
        return head_commit["id"]  # already committed by a previous attempt
    result = await gl.create_commit(project_id, branch=branch, message=f"{message}\n\n{marker}",
                                    actions=commit_actions(changes))
    return result["id"]


async def create_or_update_mr(gl: GitLabClient, project_id: int, *, source: str, target: str, title: str,
                              description: str, labels: list[str]) -> dict:
    existing, _ = await gl.list_merge_requests(project_id, state="opened", source_branch=source)
    for mr in existing:
        if mr.get("target_branch") == target:
            return await gl.update_merge_request(project_id, mr["iid"], description=description,
                                                 add_labels=",".join(labels))
    return await gl.create_merge_request(project_id, source_branch=source, target_branch=target, title=title,
                                         description=description, labels=labels)


async def comment_once(gl: GitLabClient, project_id: int, issue_iid: int, body: str, marker: str) -> bool:
    notes = await gl.list_issue_notes(project_id, issue_iid)
    if any(marker in (n.get("body") or "") for n in notes):
        return False
    await gl.create_issue_note(project_id, issue_iid, f"{body}\n\n<!-- {marker} -->")
    return True


def mr_description(state: dict, *, task_url: str | None, changes: list[FileChange], close_issue: bool) -> str:
    plan = state.get("implementation_plan") or {}
    issue_analysis = state.get("issue_analysis") or {}
    tests = state.get("test_results") or {}
    review = state.get("review_results") or {}
    lines = ["## Summary", plan.get("summary") or state.get("task_title", ""), ""]
    if state.get("issue_id"):
        lines += [f"{'Closes' if close_issue else 'Related to'} #{state['issue_id']}", ""]
    if issue_analysis.get("problem_statement"):
        lines += ["## Problem analysis", issue_analysis["problem_statement"], ""]
        for h in (issue_analysis.get("root_cause_hypotheses") or [])[:3]:
            lines.append(f"- Root cause ({h.get('confidence', '?')} confidence): {h.get('hypothesis')}")
        lines.append("")
    lines += ["## Implementation"]
    for s in plan.get("steps", []):
        lines.append(f"{s.get('step')}. {s.get('description')}")
    lines += ["", "## Files modified"]
    for c in changes:
        lines.append(f"- `{c.path}` ({c.change_type}, +{c.additions}/-{c.deletions})")
    lines += ["", "## Tests"]
    runs = tests.get("runs") or []
    if not runs:
        lines.append(f"- Tests were not executed ({tests.get('reason', 'no execution profile matched')}).")
    for r in runs:
        lines.append(f"- `{r['command']}`: **{r['status']}** (passed {r['passed']}, failed {r['failed']}, "
                     f"skipped {r['skipped']})")
    lines += ["", "## Code review"]
    if review:
        counts = review.get("counts", {})
        lines.append(f"Verdict: **{review.get('verdict', 'n/a')}** — critical {counts.get('critical', 0)}, high "
                     f"{counts.get('high', 0)}, medium {counts.get('medium', 0)}, low {counts.get('low', 0)}")
        if review.get("summary"):
            lines.append(review["summary"])
    else:
        lines.append("Automated review was not required for this task.")
    lines += ["", "## Known limitations"]
    limits = (issue_analysis.get("missing_information") or []) + (plan.get("risks") or [])
    lines += [f"- {x}" for x in limits[:8]] or ["- None identified."]
    lines += ["", "---", "> **AI-generated change.** Produced by CodePilot Enterprise agents under human governance. "
              "Review carefully before merging."]
    if task_url:
        lines.append(f"> Task: {task_url}")
    return "\n".join(lines)
