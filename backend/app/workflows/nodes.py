"""LangGraph nodes of the engineering workflow.

Each node: (1) checks cancellation + heartbeats, (2) updates persistent status/stage, (3) does its work
through agents or services, (4) persists artifacts, (5) returns a serializable state update.
Nodes are safe to re-execute (after a crash the graph resumes from the last checkpoint).
"""

import fnmatch
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from langgraph.types import interrupt
from sqlalchemy import delete, select

from app.agents.architecture_agent.agent import ArchitectureAgent
from app.agents.base.base_agent import AgentContext
from app.agents.base.schemas import ImplementationPlan
from app.agents.coding_agent.agent import CodingAgent
from app.agents.gitlab_agent import service as gitlab_agent
from app.agents.issue_investigator.agent import IssueInvestigatorAgent
from app.agents.planning_agent.agent import PlanningAgent
from app.agents.repository_analyzer.agent import RepositoryAnalyzerAgent
from app.agents.review_agent.agent import ReviewAgent
from app.agents.testing_agent.agent import TestingAgent
from app.config import get_settings
from app.core.exceptions import ApplicationError, AuthorizationError, ValidationError, WorkflowError
from app.core.permissions import GITLAB_DEVELOPER
from app.core.secret_scanner import scan_added_lines, scan_text
from app.database.models import (
    CodeChange,
    CodeReview,
    EngineeringTask,
    ExecutionProfile,
    GitLabInstance,
    MergeRequest,
    ReviewFinding,
    TaskArtifact,
    TestRun,
)
from app.modules.ai_providers.model_registry import AgentRuntimeResolver
from app.modules.approvals.policy_engine import SEVERITY_RANK, PolicyService, SecurityPolicy
from app.modules.approvals.service import ApprovalService, ApprovalType
from app.modules.engineering_tasks.events import TaskEventService
from app.modules.engineering_tasks.lifecycle import Stage, TaskStatus
from app.modules.execution.command_validator import classify
from app.modules.execution.package_sources import get_package_sources
from app.modules.execution.schemas import DependencySpec, SandboxCommand, SandboxProfile, SandboxRequest
from app.modules.gitlab.client import GitLabClient, access_level_of
from app.modules.gitlab.http import build_http_client
from app.modules.gitlab.token_provider import TokenProvider
from app.modules.repository_intelligence.context_builder import build_context, snapshot
from app.modules.repository_intelligence.workspace import Workspace, sha256
from app.workflows.deps import WorkflowDeps
from app.workflows.state import EngineeringTaskState

log = logging.getLogger(__name__)
MAX_CODING_FILES = 25
MAX_DIFF_CHARS = 80_000


def _applies(command: dict, names: set[str]) -> bool:
    """``when_exists`` / ``unless_exists``: glob patterns matched against the repository's top-level entries."""
    def any_match(patterns) -> bool:
        return any(fnmatch.filter(names, p) for p in patterns or [])

    if command.get("when_exists") and not any_match(command["when_exists"]):
        return False
    return not any_match(command.get("unless_exists"))


class WorkflowCancelled(Exception):
    pass


class WorkflowNodes:
    def __init__(self, deps: WorkflowDeps) -> None:
        self.deps = deps
        self.sf = deps.session_factory

    # ================================================================== helpers
    @asynccontextmanager
    async def _task(self, state: EngineeringTaskState, *, check_cancel: bool = True):
        async with self.sf() as db:
            task = await db.get(EngineeringTask, uuid.UUID(state["task_id"]))
            if task is None:
                raise WorkflowError("Task no longer exists.")
            if check_cancel and task.cancel_requested:
                raise WorkflowCancelled()
            task.heartbeat_at = datetime.now(UTC)
            yield db, task, TaskEventService(db)
            await db.commit()

    async def _begin(self, state, stage: Stage, status: TaskStatus, agent: str | None = None,
                     iteration: int | None = None, detail: str | None = None) -> None:
        async with self._task(state) as (db, task, ev):
            await ev.set_status(task, status)
            await ev.set_stage(task, stage.value, "running", iteration=iteration, agent=agent, detail=detail)

    async def _finish(self, state, stage: Stage, status: str = "completed", *, detail: str | None = None,
                      iteration: int | None = None, event: tuple[str, str] | None = None, data: dict | None = None,
                      level: str = "info") -> None:
        async with self._task(state, check_cancel=False) as (db, task, ev):
            await ev.set_stage(task, stage.value, status, detail=detail, iteration=iteration)
            if event:
                await ev.emit(task, event[0], event[1], stage=stage.value, data=data or {}, level=level)

    async def _artifact(self, state, kind: str, content: dict, iteration: int = 1) -> None:
        async with self.sf() as db:
            row = (await db.execute(select(TaskArtifact).where(
                TaskArtifact.task_id == uuid.UUID(state["task_id"]), TaskArtifact.kind == kind,
                TaskArtifact.iteration == iteration))).scalar_one_or_none()
            if row is None:
                db.add(TaskArtifact(task_id=uuid.UUID(state["task_id"]), kind=kind, iteration=iteration,
                                    content=content))
            else:
                row.content = content
            await db.commit()

    def _ctx(self, state, stage: Stage, iteration: int = 1) -> AgentContext:
        return AgentContext(self.sf, uuid.UUID(state["org_id"]), uuid.UUID(state["task_id"]), stage.value, iteration)

    async def _security(self, state) -> SecurityPolicy:
        async with self.sf() as db:
            return await PolicyService(db).security(uuid.UUID(state["org_id"]), uuid.UUID(state["project_id"]))

    async def _workspace(self, state) -> Workspace:
        return Workspace(state["task_id"], await self._security(state))

    async def _index_candidates(self, state, texts: list[str], seeds: list[str] | None = None) -> list:
        """Candidates from the persistent repository index of the task's base branch (if indexed)."""
        from app.modules.repository_intelligence.search import index_candidates

        try:
            async with self.sf() as db:
                return await index_candidates(db, org_id=uuid.UUID(state["org_id"]),
                                              project_id=uuid.UUID(state["project_id"]), branch=state["base_branch"],
                                              query_texts=texts, seed_paths=seeds)
        except Exception as exc:  # noqa: BLE001 - the index is an accelerator, never a hard dependency
            log.warning("Repository index lookup failed: %s", exc)
            return []

    async def _context_budget(self, state, agent_name: str, share: float = 0.45) -> int:
        async with self.sf() as db:
            runtime = await AgentRuntimeResolver(db).resolve(uuid.UUID(state["org_id"]), agent_name)
        return max(2000, int((runtime.context_window - runtime.params.max_output_tokens) * share))

    @asynccontextmanager
    async def _gitlab(self, state, *, require_write: bool = False):
        """GitLab client authenticated as the task's initiating user (never a shared admin token)."""
        token, scopes = await TokenProvider(self.sf).get_access_token(uuid.UUID(state["user_id"]),
                                                                      uuid.UUID(state["instance_id"]))
        if require_write and "api" not in scopes:
            raise AuthorizationError("The initiating user's GitLab authorization lacks the 'api' scope.",
                                     code="gitlab_scope_missing")
        async with self.sf() as db:
            instance = await db.get(GitLabInstance, uuid.UUID(state["instance_id"]))
        client = GitLabClient(build_http_client(instance), token)
        try:
            yield client
        finally:
            await client.aclose()

    async def _verify_write_access(self, state, gl: GitLabClient) -> None:
        project = await gl.get_project(state["gitlab_project_id"])
        if access_level_of(project) < GITLAB_DEVELOPER:
            raise AuthorizationError("The initiating user no longer has Developer access to this project.",
                                     code="gitlab_access_insufficient")

    def _settings(self, state) -> dict:
        return state.get("settings") or {}

    # ================================================================== nodes
    async def initialize(self, state: EngineeringTaskState) -> dict:
        async with self._task(state) as (db, task, ev):
            await ev.set_status(task, TaskStatus.INITIALIZING, message="Preparing repository workspace")
            task.execution_started_at = task.execution_started_at or datetime.now(UTC)
            project = task.project
            update = {"project_id": str(project.id), "instance_id": str(project.instance_id),
                      "gitlab_project_id": project.gitlab_project_id, "project_path": project.path_with_namespace,
                      "issue_id": task.issue_iid, "base_branch": task.base_branch, "task_title": task.title,
                      "task_description": task.description, "task_type": task.task_type,
                      "settings": dict(task.settings or {}), "working_branch": task.working_branch}
        state = {**state, **update}
        sec = await self._security(state)
        async with self._gitlab(state) as gl:
            data = await gl.get_project(state["gitlab_project_id"])
            if access_level_of(data) < GITLAB_DEVELOPER:
                raise AuthorizationError("The initiating user needs Developer access in GitLab.",
                                         code="gitlab_access_insufficient")
            branch = await gl.get_branch(state["gitlab_project_id"], state["base_branch"])
            if branch is None:
                raise ValidationError(f"Base branch '{state['base_branch']}' no longer exists.")
            sha = branch["commit"]["id"]
            archive = await gl.download_archive(state["gitlab_project_id"], sha,
                                                sec.max_repository_size_mb * 1024 * 1024)
        ws = Workspace(state["task_id"], sec)
        count = ws.extract_archive(archive)
        async with self._task(state) as (db, task, ev):
            await ev.emit(task, "repository.synchronized",
                          f"Workspace prepared from {state['base_branch']}@{sha[:8]} ({count} files)",
                          data={"commit_sha": sha, "files": count})
        return {**update, "default_branch": data.get("default_branch"), "base_commit_sha": sha,
                "repository_path": ws.relative_work_path, "coding_iteration": 0, "extra_iterations": 0,
                "review_cycles": 0, "plan_version": 0, "approved_commands": [], "approved_high_risk": [],
                "changed_files": [], "errors": [], "committed_revision": 0, "route": ""}

    async def repository_analysis(self, state: EngineeringTaskState) -> dict:
        await self._begin(state, Stage.REPOSITORY_ANALYSIS, TaskStatus.ANALYZING, "repository_analyzer")
        ws = await self._workspace(state)
        snap = snapshot(ws)
        snap_dict = {"languages": snap.languages, "outline": snap.outline, "manifests": snap.manifests,
                     "symbols": snap.symbols, "test_files": snap.test_files}
        out = await RepositoryAnalyzerAgent().run(self._ctx(state, Stage.REPOSITORY_ANALYSIS), {
            "project": state["project_path"], "branch": state["base_branch"], "snapshot": snap_dict})
        result = out.model_dump()
        result["_stats"] = {"files_scanned": len(snap.files), "test_files": len(snap.test_files),
                            "languages": snap.languages}
        await self._artifact(state, "repository_analysis", result)
        await self._finish(state, Stage.REPOSITORY_ANALYSIS, detail=out.project_type)
        return {"repository_context": result}

    async def issue_investigation(self, state: EngineeringTaskState) -> dict:
        await self._begin(state, Stage.ISSUE_INVESTIGATION, TaskStatus.ANALYZING, "issue_investigator")
        issue = None
        if state.get("issue_id"):
            async with self._gitlab(state) as gl:
                raw = await gl.get_issue(state["gitlab_project_id"], state["issue_id"])
                notes = await gl.list_issue_notes(state["gitlab_project_id"], state["issue_id"])
            issue = {"iid": raw["iid"], "title": raw["title"], "description": raw.get("description") or "",
                     "labels": raw.get("labels", []),
                     "comments": [{"author": (n.get("author") or {}).get("username"), "body": n.get("body") or ""}
                                  for n in notes if not n.get("system")][:50]}
        ws = await self._workspace(state)
        texts = [state["task_title"], state["task_description"]]
        if issue:
            texts += [issue["title"], issue["description"]]
        budget = await self._context_budget(state, "issue_investigator")
        files = build_context(ws, query_texts=texts, token_budget=budget,
                              index_candidates=await self._index_candidates(state, texts))
        async with self._task(state) as (db, task, ev):
            inp = {"task_type": state["task_type"], "title": state["task_title"],
                   "description": state["task_description"], "expected_outcome": task.expected_outcome,
                   "issue": issue, "repository_analysis": state["repository_context"],
                   "context_files": [{"path": f.path, "content": f.content} for f in files]}
        out = await IssueInvestigatorAgent().run(self._ctx(state, Stage.ISSUE_INVESTIGATION), inp)
        result = out.model_dump()
        result["_context_files"] = [f.path for f in files]
        await self._artifact(state, "issue_analysis", result)
        await self._finish(state, Stage.ISSUE_INVESTIGATION, detail=f"confidence: {out.investigation_confidence}")
        return {"issue": issue, "issue_analysis": result}

    async def architecture(self, state: EngineeringTaskState) -> dict:
        await self._begin(state, Stage.ARCHITECTURE, TaskStatus.ANALYZING, "architecture_agent")
        ws = await self._workspace(state)
        ia = state["issue_analysis"]
        texts = [state["task_title"], ia.get("problem_statement", "")]
        files = build_context(ws, query_texts=texts, hint_files=ia.get("related_files", []),
                              token_budget=await self._context_budget(state, "architecture_agent"),
                              index_candidates=await self._index_candidates(state, texts,
                                                                            ia.get("related_files", [])))
        out = await ArchitectureAgent().run(self._ctx(state, Stage.ARCHITECTURE), {
            "title": state["task_title"], "task_type": state["task_type"],
            "repository_analysis": state["repository_context"], "issue_analysis": ia,
            "context_files": [{"path": f.path, "content": f.content} for f in files]})
        result = out.model_dump()
        await self._artifact(state, "architecture_analysis", result)
        await self._finish(state, Stage.ARCHITECTURE)
        return {"architecture_analysis": result}

    async def planning(self, state: EngineeringTaskState) -> dict:
        version = (state.get("plan_version") or 0) + 1
        await self._begin(state, Stage.PLANNING, TaskStatus.PLANNING, "planning_agent", iteration=version)
        ws = await self._workspace(state)
        arch = state["architecture_analysis"]
        hints = list(dict.fromkeys(arch.get("files_likely_to_change", []) +
                                   state["issue_analysis"].get("related_files", [])))
        texts = [state["task_title"], arch.get("proposed_solution", "")]
        files = build_context(ws, query_texts=texts, hint_files=hints,
                              token_budget=await self._context_budget(state, "planning_agent", 0.35),
                              index_candidates=await self._index_candidates(state, texts, hints))
        async with self._task(state) as (db, task, ev):
            inp = {"title": state["task_title"], "task_type": state["task_type"],
                   "acceptance_criteria": task.acceptance_criteria, "additional_instructions":
                   task.additional_instructions, "issue_analysis": state["issue_analysis"],
                   "architecture_analysis": arch,
                   "context_files": [{"path": f.path, "content": f.content} for f in files],
                   "previous_plan": state.get("implementation_plan"), "feedback": state.get("plan_feedback")}
        out = await PlanningAgent().run(self._ctx(state, Stage.PLANNING, version), inp)
        plan = out.model_dump()
        await self._artifact(state, "implementation_plan", plan, iteration=version)
        await self._finish(state, Stage.PLANNING, iteration=version, detail=f"{len(out.steps)} steps",
                           event=("plan.generated",
                                  f"Implementation plan v{version} generated ({len(out.steps)} steps)"),
                           data={"version": version})
        return {"implementation_plan": plan, "plan_version": version, "plan_feedback": None}

    # ------------------------------------------------------------------ approvals
    async def _await_approval(self, state, *, atype: ApprovalType, key: str, title: str, payload: dict,
                              stage: Stage, status: TaskStatus, priority: str = "normal") -> dict:
        """Create (idempotently) a pending approval, pause via LangGraph interrupt, return the decision."""
        async with self._task(state) as (db, task, ev):
            approval = await ApprovalService(db).get_or_create(task, atype, key, title=title, payload=payload,
                                                               priority=priority)
            approval_id, approval_status = approval.id, approval.status
            if approval_status == "pending":
                await ev.set_status(task, status, message=f"Awaiting approval: {title}")
                await ev.set_stage(task, stage.value, "awaiting", detail=title)
        if approval_status == "pending":
            interrupt({"approval_id": str(approval_id), "approval_type": atype.value, "title": title})
        async with self._task(state) as (db, task, ev):
            from app.database.models import TaskApproval

            approval = await db.get(TaskApproval, approval_id)
            if approval.status == "pending":
                raise WorkflowError("Workflow resumed but the approval is still pending.", code="approval_pending")
            if approval.status == "expired":
                raise WorkflowCancelled()
            return {"decision": approval.status, **(approval.decision_payload or {})}

    async def plan_approval(self, state: EngineeringTaskState) -> dict:
        if not self._settings(state).get("require_plan_approval"):
            await self._finish(state, Stage.PLAN_APPROVAL, "skipped", detail="Not required by policy")
            return {"plan_approved": True, "route": "approved"}
        v = state["plan_version"]
        d = await self._await_approval(
            state, atype=ApprovalType.IMPLEMENTATION_PLAN, key=f"plan:v{v}",
            title=f"Approve implementation plan v{v}", stage=Stage.PLAN_APPROVAL, status=TaskStatus.AWAITING_APPROVAL,
            payload={"plan_version": v, "summary": state["implementation_plan"].get("summary"),
                     "steps": len(state["implementation_plan"].get("steps", []))})
        if d["decision"] == "approved":
            update: dict = {"plan_approved": True, "route": "approved"}
            if d.get("edited_plan"):
                plan = ImplementationPlan.model_validate(d["edited_plan"]).model_dump()
                update.update(implementation_plan=plan, plan_version=v + 1)
                await self._artifact(state, "implementation_plan", {**plan, "_edited_by": d.get("decided_by")},
                                     iteration=v + 1)
            await self._finish(state, Stage.PLAN_APPROVAL, detail=f"Approved by {d.get('decided_by')}")
            return update
        if d["decision"] == "changes_requested":
            await self._finish(state, Stage.PLAN_APPROVAL, "pending", detail="Changes requested")
            return {"plan_feedback": d.get("comment"), "route": "revise"}
        await self._finish(state, Stage.PLAN_APPROVAL, "failed", detail="Plan rejected")
        return {"route": "rejected", "outcome": "Implementation plan rejected"}

    async def modification_approval(self, state: EngineeringTaskState) -> dict:
        if not self._settings(state).get("require_code_modification_approval"):
            return {"route": "approved"}
        d = await self._await_approval(
            state, atype=ApprovalType.CODE_MODIFICATION, key="code_modification",
            title="Allow agents to create a working branch and modify the repository", stage=Stage.BRANCH,
            status=TaskStatus.AWAITING_APPROVAL, payload={"base_branch": state["base_branch"]})
        if d["decision"] == "approved":
            return {"route": "approved"}
        return {"route": "rejected", "outcome": "Repository modification was not approved"}

    # ------------------------------------------------------------------ branch & coding
    async def create_branch(self, state: EngineeringTaskState) -> dict:
        await self._begin(state, Stage.BRANCH, TaskStatus.CODING, "gitlab_agent")
        sec = await self._security(state)
        desired = gitlab_agent.branch_name(self._settings(state).get("branch_prefix", "ai-agent/"),
                                           state.get("issue_id"), state["task_title"])
        async with self._gitlab(state, require_write=True) as gl:
            await self._verify_write_access(state, gl)
            name, created = await gitlab_agent.create_working_branch(
                gl, state["gitlab_project_id"], desired=desired, base_sha=state["base_commit_sha"],
                existing=state.get("working_branch"), default_branch=state.get("default_branch"),
                policy_patterns=sec.protected_branch_patterns)
        async with self._task(state) as (db, task, ev):
            task.working_branch = name
            await ev.emit(task, "branch.created" if created else "branch.reused",
                          f"Working branch {name} {'created' if created else 'reused'} from "
                          f"{state['base_branch']}@{state['base_commit_sha'][:8]}", agent="gitlab_agent",
                          stage=Stage.BRANCH.value, data={"branch": name})
        from app.modules.audit.service import record_audit

        async with self.sf() as db:
            await record_audit(db, action="gitlab.branch_created" if created else "gitlab.branch_reused",
                               org_id=uuid.UUID(state["org_id"]), user_id=uuid.UUID(state["user_id"]),
                               resource_type="engineering_task", resource_id=state["task_id"],
                               metadata={"branch": name, "project": state["project_path"]})
            await db.commit()
        await self._finish(state, Stage.BRANCH, detail=name)
        return {"working_branch": name}

    def _max_iterations(self, state) -> int:
        return int(self._settings(state).get("max_coding_iterations", 3)) + int(state.get("extra_iterations") or 0)

    async def coding(self, state: EngineeringTaskState) -> dict:
        iteration = (state.get("coding_iteration") or 0) + 1
        status = TaskStatus.CODING if iteration == 1 else TaskStatus.FIXING
        await self._begin(state, Stage.CODING, status, "coding_agent", iteration=iteration,
                          detail=f"Iteration {iteration} of {self._max_iterations(state)}")
        ws = await self._workspace(state)
        plan, arch = state["implementation_plan"], state["architecture_analysis"]
        wanted: list[str] = []
        for step in plan.get("steps", []):
            wanted += step.get("files", [])
        wanted += arch.get("files_likely_to_change", []) + (state.get("changed_files") or [])
        wanted += [f for fa in (state.get("test_results") or {}).get("analysis", {}).get("failures", [])
                   for f in fa.get("files", [])]
        budget = await self._context_budget(state, "coding_agent", 0.5)
        files, used = [], 0
        for path in list(dict.fromkeys(p.strip().lstrip("/") for p in wanted if p))[:MAX_CODING_FILES]:
            try:
                content = ws.read(path)
            except ValidationError:
                continue
            if content is None:
                continue
            tokens = len(content) // 4
            if used + tokens > budget:
                continue
            used += tokens
            files.append({"path": path, "content": content})
        out = await CodingAgent().run(self._ctx(state, Stage.CODING, iteration), {
            "title": state["task_title"], "task_type": state["task_type"], "iteration": iteration, "plan": plan,
            "architecture_analysis": arch, "files": files, "feedback": state.get("feedback"),
            "changed_files": state.get("changed_files")})

        sec = ws.security
        applied, problems, explanations = [], [], {}
        for change in out.changes:
            path = change.path.strip().lstrip("/")
            try:
                if change.action == "delete":
                    if ws.delete(path):
                        applied.append(path)
                    continue
                if change.action == "create" or (change.content is not None and not change.edits):
                    if change.content is None:
                        raise ValidationError("missing content")
                    new = change.content
                else:
                    current = ws.read(path)
                    if current is None:
                        raise ValidationError("file does not exist; use action 'create'")
                    new = current
                    for e in change.edits:
                        n = new.count(e.search)
                        if n != 1:
                            raise ValidationError(f"search text found {n} times (must be exactly once)")
                        new = new.replace(e.search, e.replace, 1)
                if sec.secret_scanning_enabled:
                    before = set((ws.read(path) or "").splitlines()) if change.action != "create" else set()
                    added = [ln for ln in new.splitlines() if ln not in before]
                    found = scan_text("\n".join(added))
                    if found:
                        kinds = ", ".join(sorted({f.kind for f in found}))
                        raise ValidationError(f"content appears to contain a secret or credential ({kinds}); "
                                              "change rejected - read secrets from configuration instead")
                ws.write(path, new)
                applied.append(path)
                explanations[path] = change.explanation
            except ValidationError as exc:
                problems.append(f"{path}: {exc.message}")

        changes = ws.changes()
        async with self._task(state) as (db, task, ev):
            await db.execute(delete(CodeChange).where(CodeChange.task_id == task.id, CodeChange.iteration == iteration))
            prev = {c.file_path: c.explanation for c in (await db.execute(select(CodeChange).where(
                CodeChange.task_id == task.id))).scalars()}
            for c in changes:
                db.add(CodeChange(task_id=task.id, iteration=iteration, file_path=c.path, change_type=c.change_type,
                                  old_content_hash=sha256(c.original), new_content_hash=sha256(c.new),
                                  original_content=c.original, new_content=c.new, diff_content=c.diff,
                                  additions=c.additions, deletions=c.deletions,
                                  explanation=explanations.get(c.path) or prev.get(c.path)))
            task.coding_iterations = iteration
            for p in problems:
                await ev.emit(task, "code.change_rejected", f"Change not applied — {p}", level="warning",
                              agent="coding_agent", stage=Stage.CODING.value)
            await ev.emit(task, "code.changed",
                          f"Iteration {iteration}: {len(applied)} file(s) changed, {len(changes)} file(s) differ "
                          "from base", agent="coding_agent", stage=Stage.CODING.value,
                          data={"iteration": iteration, "files": [c.path for c in changes], "summary": out.summary})
        if not changes:
            raise WorkflowError("The coding agent did not produce any applicable change." +
                                (f" Problems: {'; '.join(problems)[:500]}" if problems else ""),
                                code="no_changes", retryable=True)
        await self._finish(state, Stage.CODING, iteration=iteration, detail=f"{len(changes)} files")
        feedback = None
        if problems:
            feedback = "Some changes could not be applied:\n" + "\n".join(problems)
        return {"coding_iteration": iteration, "changed_files": [c.path for c in changes],
                "code_changes": {"summary": out.summary, "notes": out.notes,
                                 "files": {c.path: {"type": c.change_type, "+": c.additions, "-": c.deletions}
                                           for c in changes}},
                "feedback": feedback, "test_status": None, "review_verdict": None}

    async def change_approval(self, state: EngineeringTaskState) -> dict:
        sec = await self._security(state)
        risky = {f: sec.high_risk_reasons(f) for f in state.get("changed_files", [])}
        risky = {f: r for f, r in risky.items() if r and f not in (state.get("approved_high_risk") or [])}
        if not risky:
            return {"route": "approved"}
        key = "high_risk:" + sha256("|".join(sorted(risky)))[:16]
        d = await self._await_approval(
            state, atype=ApprovalType.HIGH_RISK_CHANGE, key=key, priority="high",
            title=f"Approve high-risk changes ({len(risky)} file(s))", stage=Stage.CODING,
            status=TaskStatus.AWAITING_APPROVAL,
            payload={"files": [{"path": f, "reasons": r} for f, r in risky.items()]})
        if d["decision"] == "approved":
            await self._finish(state, Stage.CODING, detail="High-risk changes approved")
            return {"route": "approved", "approved_high_risk": (state.get("approved_high_risk") or []) + list(risky)}
        if d["decision"] == "changes_requested":
            return {"route": "revise", "feedback": f"Reviewer feedback on high-risk changes: {d.get('comment')}",
                    "extra_iterations": (state.get("extra_iterations") or 0) + 1}
        return {"route": "rejected", "outcome": "High-risk changes were rejected"}

    # ------------------------------------------------------------------ testing
    async def test_planning(self, state: EngineeringTaskState) -> dict:
        if not self._settings(state).get("automatic_test_execution", True):
            await self._finish(state, Stage.TESTING, "skipped", detail="Automatic test execution disabled")
            return {"planned_commands": [], "pending_commands": [], "execution_profile": None}
        ws = await self._workspace(state)
        sec = ws.security
        async with self.sf() as db:
            q = select(ExecutionProfile).where(ExecutionProfile.organization_id == uuid.UUID(state["org_id"]),
                                               ExecutionProfile.enabled.is_(True))
            profiles = (await db.execute(q.order_by(ExecutionProfile.name))).scalars().all()
        chosen = None
        wanted = self._settings(state).get("execution_profile_id")
        names = {p.name for p in ws.work.iterdir()} if ws.work.is_dir() else set()
        if wanted:
            chosen = next((p for p in profiles if str(p.id) == wanted), None)
        if chosen is None:
            for p in profiles:
                if any(fnmatch.filter(names, pattern) for pattern in p.detect_files or []):
                    chosen = p
                    break
        if chosen is None:
            await self._finish(state, Stage.TESTING, "skipped", detail="No execution profile matches this repository",
                               event=("test.skipped", "No execution profile matches this repository; tests skipped"),
                               level="warning")
            return {"planned_commands": [], "pending_commands": [], "execution_profile": None,
                    "test_results": {"runs": [], "reason": "no matching execution profile"}}
        network = chosen.network_policy == "bridge" and sec.network_access_policy != "deny"
        planned, pending, denied = [], [], []
        # Dependency step: runs first, behind the package proxy (allow-listed registries/mirrors only).
        dep_commands = [c for c in chosen.dependency_commands or [] if _applies(c, names)]
        if dep_commands:
            async with self.sf() as db:
                sources = await get_package_sources(db, uuid.UUID(state["org_id"]))
            if not sources.enabled:
                async with self._task(state) as (db, task, ev):
                    await ev.emit(task, "test.dependencies_skipped",
                                  "Project dependencies are not installed: package sources are disabled (Admin "
                                  "Settings → Configuration → Execution → Package sources)",
                                  level="warning", stage=Stage.TESTING.value)
                dep_commands = []
        for c in dep_commands:
            dec = classify(c["command"], allowed_templates=chosen.allowed_commands or [],
                           package_install_policy=chosen.package_install_policy, network_enabled=True)
            item = {"kind": "dependencies", "command": dec.command, "argv": dec.argv, "reason": dec.reason}
            if dec.status == "allowed" or (dec.status == "approval" and
                                           dec.command in (state.get("approved_commands") or [])):
                planned.append(item)
            elif dec.status == "approval":
                pending.append(item)
            else:
                denied.append(item)
        for c in chosen.default_commands or []:
            if c.get("when_exists") and not any(ws.is_file(f) for f in c["when_exists"]):
                continue
            dec = classify(c["command"], allowed_templates=chosen.allowed_commands or [],
                           package_install_policy=chosen.package_install_policy, network_enabled=network)
            item = {"kind": c.get("kind", "test"), "command": dec.command, "argv": dec.argv, "reason": dec.reason}
            pre_approved = dec.command in (state.get("approved_commands") or [])
            if dec.status == "allowed" and network and sec.network_access_policy == "approval":
                # Security policy: sandbox runs with network access need a human decision.
                dec.status = "approval"
                item["reason"] = "runs with network access (security policy requires approval)"
            if dec.status == "allowed" or (dec.status == "approval" and pre_approved):
                planned.append(item)
            elif dec.status == "approval":
                pending.append(item)
            else:
                denied.append(item)
        if denied:
            async with self._task(state) as (db, task, ev):
                for d in denied:
                    await ev.emit(task, "test.command_denied",
                                  f"Command denied by policy: {d['command']} ({d['reason']})",
                                  level="warning", stage=Stage.TESTING.value)
        return {"planned_commands": planned, "pending_commands": pending, "execution_profile": str(chosen.id)}

    async def command_approval(self, state: EngineeringTaskState) -> dict:
        pending = state.get("pending_commands") or []
        if not pending:
            return {}
        key = "commands:" + sha256("|".join(c["command"] for c in pending))[:16]
        d = await self._await_approval(
            state, atype=ApprovalType.SENSITIVE_COMMAND, key=key, priority="high",
            title=f"Allow {len(pending)} sensitive command(s) in the sandbox", stage=Stage.TESTING,
            status=TaskStatus.AWAITING_APPROVAL, payload={"commands": pending})
        if d["decision"] == "approved":
            return {"planned_commands": (state.get("planned_commands") or []) + pending, "pending_commands": [],
                    "approved_commands": (state.get("approved_commands") or []) + [c["command"] for c in pending]}
        return {"pending_commands": []}

    async def testing(self, state: EngineeringTaskState) -> dict:
        commands = state.get("planned_commands") or []
        iteration = state.get("coding_iteration", 1)
        if not state.get("execution_profile") or not commands:
            if state.get("execution_profile") and not commands:
                await self._finish(state, Stage.TESTING, "skipped", detail="No permitted test commands")
            return {"test_status": "skipped",
                    "test_results": state.get("test_results") or {"runs": [], "reason": "no permitted commands"}}
        await self._begin(state, Stage.TESTING, TaskStatus.TESTING, "testing_agent", iteration=iteration)
        async with self.sf() as db:
            profile = await db.get(ExecutionProfile, uuid.UUID(state["execution_profile"]))
            sources = await get_package_sources(db, uuid.UUID(state["org_id"]))
        dependencies = None
        if any(c["kind"] == "dependencies" for c in commands):
            if sources.enabled:
                dependencies = DependencySpec(
                    paths=profile.dependency_paths or [], key_files=profile.dependency_key_files or [],
                    cache_scope=state["project_id"], cache_enabled=sources.cache_enabled,
                    allowed_hosts=sources.effective_hosts(), pip_index_url=sources.pip_index_url,
                    npm_registry=sources.npm_registry, maven_mirror_url=sources.maven_mirror_url,
                    nuget_source_url=sources.nuget_source_url, ca_certificate=sources.ca_certificate)
            else:  # disabled since planning
                commands = [c for c in commands if c["kind"] != "dependencies"]
        async with self._task(state) as (db, task, ev):
            await ev.emit(task, "test.started", f"Running {len(commands)} command(s) in sandbox '{profile.name}'",
                          agent="testing_agent", stage=Stage.TESTING.value,
                          data={"commands": [c["command"] for c in commands], "image": profile.image,
                                "dependency_step": dependencies is not None})
        request = SandboxRequest(
            task_id=state["task_id"], run_id=f"{state['task_id']}-{iteration}-{uuid.uuid4().hex[:6]}",
            workspace=state["repository_path"],
            profile=SandboxProfile(name=profile.name, image=profile.image, cpu_limit=profile.cpu_limit,
                                   memory_limit_mb=profile.memory_limit_mb, pids_limit=profile.pids_limit,
                                   timeout_seconds=profile.timeout_seconds, network_policy=profile.network_policy,
                                   environment=profile.environment or {}),
            commands=[SandboxCommand(kind=c["kind"], command=c["command"], argv=c["argv"]) for c in commands],
            dependencies=dependencies)
        result = await self.deps.sandbox.run(request)
        if result.error:
            async with self._task(state) as (db, task, ev):
                await ev.emit(task, "test.dependencies_failed", result.error, level="warning",
                              agent="testing_agent", stage=Stage.TESTING.value)
        runs = [r.model_dump() for r in result.results]
        failed = [r for r in runs if r["status"] != "passed"]
        analysis = None
        if failed:
            out = await TestingAgent().run(self._ctx(state, Stage.TESTING, iteration), {
                "title": state["task_title"], "changed_files": state.get("changed_files", []), "results": runs,
                "network": profile.network_policy})
            analysis = out.model_dump()
        async with self._task(state) as (db, task, ev):
            await db.execute(delete(TestRun).where(TestRun.task_id == task.id, TestRun.iteration == iteration))
            for r in runs:
                db.add(TestRun(task_id=task.id, iteration=iteration, execution_profile=profile.name,
                               command=r["command"], kind=r["kind"], status=r["status"], exit_code=r["exit_code"],
                               total_tests=r["total"], passed=r["passed"], failed=r["failed"], skipped=r["skipped"],
                               duration_ms=r["duration_ms"], output=r["output"],
                               cases=[c for c in r["cases"]][:2000],
                               analysis=analysis if r["status"] != "passed" else None))
            status = "failed" if failed else "passed"
            await ev.emit(task, "test.completed",
                          f"Tests {status}: " + ", ".join(f"{r['command']} → {r['status']}" for r in runs),
                          level="warning" if failed else "info", agent="testing_agent", stage=Stage.TESTING.value,
                          data={"status": status, "iteration": iteration})
        summary = {"status": status, "runs": [{k: r[k] for k in ("command", "kind", "status", "passed", "failed",
                                                                 "skipped", "duration_ms")} for r in runs],
                   "analysis": analysis or {}}
        feedback = None
        if failed and analysis:
            env_issue = analysis.get("recommended_next_action") == "environment_issue"
            lines = [f"Automated checks failed (iteration {iteration}). {analysis.get('summary', '')}"]
            for fa in analysis.get("failures", []):
                lines.append(f"- {fa['check']}: {fa['cause']} -> {fa.get('suggested_fix', '')}")
            feedback = "\n".join(lines)
            if env_issue:
                summary["environment_issue"] = True
        await self._finish(state, Stage.TESTING, "failed" if failed else "completed", iteration=iteration,
                           detail=f"{sum(r['passed'] for r in runs)} passed, {sum(r['failed'] for r in runs)} failed")
        return {"test_status": status, "test_results": summary, "feedback": feedback}

    # ------------------------------------------------------------------ review
    async def review(self, state: EngineeringTaskState) -> dict:
        iteration = state.get("coding_iteration", 1)
        if not self._settings(state).get("require_code_review", True):
            await self._finish(state, Stage.REVIEW, "skipped", detail="Not required")
            return {"review_verdict": "skipped"}
        await self._begin(state, Stage.REVIEW, TaskStatus.REVIEWING, "review_agent", iteration=iteration)
        ws = await self._workspace(state)
        diff = "".join(c.diff for c in ws.changes())[:MAX_DIFF_CHARS]
        tr = state.get("test_results") or {}
        out = await ReviewAgent().run(self._ctx(state, Stage.REVIEW, iteration), {
            "title": state["task_title"], "task_type": state["task_type"], "plan": state["implementation_plan"],
            "diff": diff, "test_summary": {"status": state.get("test_status"), "runs": tr.get("runs", [])}})
        threshold = SEVERITY_RANK[self._settings(state).get("review_blocking_severity", "high")]
        blocking = [f for f in out.findings if f.confirmed and SEVERITY_RANK[f.severity] >= threshold]
        verdict = "changes_required" if blocking else "passed"
        counts = {s: sum(1 for f in out.findings if f.severity == s) for s in SEVERITY_RANK}
        async with self._task(state) as (db, task, ev):
            await db.execute(delete(CodeReview).where(CodeReview.task_id == task.id, CodeReview.iteration == iteration))
            review = CodeReview(task_id=task.id, iteration=iteration, status=verdict, summary=out.summary,
                                findings_count=len(out.findings), critical_count=counts["critical"],
                                high_count=counts["high"], medium_count=counts["medium"], low_count=counts["low"],
                                info_count=counts["info"])
            review.findings = [ReviewFinding(**f.model_dump()) for f in out.findings]
            db.add(review)
            await ev.emit(task, "review.completed",
                          f"Code review: {verdict.replace('_', ' ')} ({len(out.findings)} findings, "
                          f"{len(blocking)} blocking)", agent="review_agent", stage=Stage.REVIEW.value,
                          level="warning" if blocking else "info", data={"verdict": verdict, "counts": counts})
        await self._finish(state, Stage.REVIEW, "failed" if blocking else "completed", iteration=iteration,
                           detail=f"{len(out.findings)} findings")
        result = {"verdict": verdict, "summary": out.summary, "counts": counts}
        update: dict = {"review_verdict": verdict, "review_results": result}
        if blocking:
            update["review_cycles"] = (state.get("review_cycles") or 0) + 1
            update["feedback"] = "Code review requires changes:\n" + "\n".join(
                f"- [{f.severity}] {f.file_path or ''}:{f.line_number or ''} {f.title}: {f.recommendation}"
                for f in blocking)
        return update

    # ------------------------------------------------------------------ intervention & MR
    async def intervention(self, state: EngineeringTaskState) -> dict:
        reason = ("automated checks are still failing" if state.get("test_status") == "failed"
                  else "code review still requires changes")
        n = state.get("coding_iteration")
        d = await self._await_approval(
            state, atype=ApprovalType.INTERVENTION, key=f"intervention:{n}:{state.get('review_cycles', 0)}",
            priority="high", title=f"Iteration budget exhausted: {reason}",
            stage=Stage.TESTING if state.get("test_status") == "failed" else Stage.REVIEW,
            status=TaskStatus.AWAITING_APPROVAL,
            payload={"reason": reason, "iterations": n, "feedback": state.get("feedback"),
                     "options": {"approve": "Proceed to merge request approval despite open issues",
                                 "request_changes": "Run one more coding iteration with your guidance",
                                 "reject": "Stop the task"}})
        if d["decision"] == "approved":
            return {"route": "proceed"}
        if d["decision"] == "changes_requested":
            fb = (state.get("feedback") or "") + f"\n\nGuidance from {d.get('decided_by')}: {d.get('comment')}"
            return {"route": "retry", "feedback": fb, "extra_iterations": (state.get("extra_iterations") or 0) + 1}
        return {"route": "abort", "outcome": "Stopped by user after iteration budget was exhausted"}

    async def mr_approval(self, state: EngineeringTaskState) -> dict:
        if not self._settings(state).get("require_mr_approval", True):
            await self._finish(state, Stage.MR_APPROVAL, "skipped", detail="Automatic MR creation permitted")
            return {"route": "approved"}
        rev = state.get("coding_iteration")
        d = await self._await_approval(
            state, atype=ApprovalType.MERGE_REQUEST, key=f"merge_request:{rev}",
            title="Approve merge request creation", stage=Stage.MR_APPROVAL, status=TaskStatus.AWAITING_MR_APPROVAL,
            payload={"files": state.get("changed_files", []), "test_status": state.get("test_status"),
                     "review_verdict": state.get("review_verdict"), "branch": state.get("working_branch")})
        if d["decision"] == "approved":
            await self._finish(state, Stage.MR_APPROVAL, detail=f"Approved by {d.get('decided_by')}")
            return {"route": "approved"}
        if d["decision"] == "changes_requested":
            await self._finish(state, Stage.MR_APPROVAL, "pending", detail="Changes requested")
            return {"route": "revise", "feedback": f"Requested changes before MR: {d.get('comment')}",
                    "extra_iterations": (state.get("extra_iterations") or 0) + 1}
        return {"route": "rejected", "outcome": "Merge request creation was rejected"}

    async def _secret_gate(self, state, changes, texts: dict[str, str]) -> None:
        """Last check before anything leaves the sandbox: added diff lines, commit message and MR text."""
        findings = []
        for ch in changes:
            findings += [{"file": ch.path, **f.as_dict()} for f in scan_added_lines(ch.diff)]
        for label, text in texts.items():
            findings += [{"file": f"<{label}>", **f.as_dict()} for f in scan_text(text)]
        if not findings:
            return
        async with self._task(state, check_cancel=False) as (db, task, ev):
            from app.modules.audit.service import record_audit

            await ev.emit(task, "security.secret_detected",
                          f"Secret scanning blocked the commit: {len(findings)} finding(s)", level="error",
                          stage=Stage.MERGE_REQUEST.value, data={"findings": findings[:20]})
            await record_audit(db, action="security.secret_detected", org_id=task.organization_id,
                               user_id=task.user_id, resource_type="engineering_task", resource_id=task.id,
                               outcome="denied", metadata={"findings": findings[:20]})
        raise AuthorizationError("Secret scanning found credentials in the changes; nothing was committed. "
                                 + "; ".join(f"{f['file']}:{f['line']} ({f['kind']})" for f in findings[:5]),
                                 code="secret_detected")

    async def create_mr(self, state: EngineeringTaskState) -> dict:
        await self._begin(state, Stage.MERGE_REQUEST, TaskStatus.CREATING_MR, "gitlab_agent")
        ws = await self._workspace(state)
        sec = ws.security
        settings = self._settings(state)
        revision = state.get("coding_iteration", 1)
        pending_changes = ws.changes(baseline="committed")
        all_changes = ws.changes()
        app_url = get_settings().post_login_url

        async with self._gitlab(state, require_write=True) as gl:
            await self._verify_write_access(state, gl)
            protected = [b["name"] for b in await gl.list_protected_branches(state["gitlab_project_id"])]

            def guard(branch: str) -> None:
                if gitlab_agent.is_protected(branch, default_branch=state.get("default_branch"),
                                             policy_patterns=sec.protected_branch_patterns, gitlab_protected=protected):
                    raise AuthorizationError(f"Refusing to commit to protected branch '{branch}'.",
                                             code="protected_branch")

            description = gitlab_agent.mr_description(state, task_url=f"{app_url}/tasks/{state['task_id']}",
                                                      changes=all_changes,
                                                      close_issue=settings.get("mr_close_issue", False))
            if sec.secret_scanning_enabled:
                await self._secret_gate(state, pending_changes, {"merge request description": description})

            sha = state.get("commit_sha")
            if pending_changes:
                kind = "fix" if state["task_type"] == "bug_fix" else "feat"
                issue_ref = f" (#{state['issue_id']})" if state.get("issue_id") else ""
                sha = await gitlab_agent.commit_changes(
                    gl, state["gitlab_project_id"], branch=state["working_branch"], changes=pending_changes,
                    message=f"{kind}: {state['task_title'][:72]}{issue_ref}",
                    marker=f"CodePilot-Task: {state['task_id']}\nCodePilot-Revision: {revision}", protected_check=guard)
            ws.mark_committed()
            prefix = "Fix" if state["task_type"] == "bug_fix" else "Draft"
            mr = await gitlab_agent.create_or_update_mr(
                gl, state["gitlab_project_id"], source=state["working_branch"], target=state["base_branch"],
                title=f"{prefix}: {state['task_title']}"[:250], description=description,
                labels=settings.get("mr_labels", ["ai-generated"]))
            commented = False
            if state.get("issue_id") and settings.get("comment_on_issue", True):
                commented = await gitlab_agent.comment_once(
                    gl, state["gitlab_project_id"], state["issue_id"],
                    f"CodePilot Enterprise opened merge request !{mr['iid']} for this issue: {mr['web_url']}",
                    marker=f"codepilot-task:{state['task_id']}:mr")

        async with self._task(state, check_cancel=False) as (db, task, ev):
            row = (await db.execute(select(MergeRequest).where(MergeRequest.task_id == task.id))).scalar_one_or_none()
            if row is None:
                row = MergeRequest(organization_id=task.organization_id, task_id=task.id, project_id=task.project_id,
                                   gitlab_mr_iid=mr["iid"], source_branch=state["working_branch"],
                                   target_branch=state["base_branch"], title=mr["title"], description=description,
                                   labels=settings.get("mr_labels", []), web_url=mr["web_url"],
                                   state=mr.get("state", "opened"), commit_sha=sha)
                db.add(row)
            else:
                row.description, row.state, row.commit_sha = description, mr.get("state", row.state), sha
            await ev.emit(task, "merge_request.created", f"Merge request !{mr['iid']} ready: {mr['web_url']}",
                          agent="gitlab_agent", stage=Stage.MERGE_REQUEST.value,
                          data={"iid": mr["iid"], "web_url": mr["web_url"], "commit_sha": sha,
                                "issue_commented": commented})
            from app.modules.audit.service import record_audit

            await record_audit(db, action="gitlab.merge_request_created", org_id=task.organization_id,
                               user_id=task.user_id, resource_type="engineering_task", resource_id=task.id,
                               metadata={"mr_iid": mr["iid"], "web_url": mr["web_url"], "commit": sha,
                                         "branch": state["working_branch"]})
        await self._finish(state, Stage.MERGE_REQUEST, detail=f"!{mr['iid']}")
        return {"commit_sha": sha, "committed_revision": revision,
                "merge_request": {"iid": mr["iid"], "web_url": mr["web_url"], "state": mr.get("state")}}

    async def finalize(self, state: EngineeringTaskState) -> dict:
        async with self._task(state, check_cancel=False) as (db, task, ev):
            mr = state.get("merge_request") or {}
            task.summary = (state.get("implementation_plan") or {}).get("summary")
            task.current_agent = None
            await ev.set_status(task, TaskStatus.COMPLETED,
                                message=f"Task completed — merge request !{mr.get('iid')} created" if mr
                                else "Task completed")
            await ev.emit(task, "task.completed", "Engineering task completed", data={"merge_request": mr})
        return {"workflow_status": "completed"}

    async def finish_stopped(self, state: EngineeringTaskState) -> dict:
        """Human rejected a gate: stop cleanly (checkpoint, branch and artifacts are preserved)."""
        async with self._task(state, check_cancel=False) as (db, task, ev):
            task.current_agent = None
            outcome = state.get("outcome") or "Stopped"
            if state.get("route") == "abort":
                task.error = {"code": "stopped_by_user", "message": outcome, "retryable": False}
                await ev.set_status(task, TaskStatus.FAILED, message=outcome)
                await ev.emit(task, "task.failed", outcome, level="error")
            else:
                await ev.set_status(task, TaskStatus.CANCELLED, message=outcome)
        return {"workflow_status": "stopped"}


def describe_error(exc: Exception) -> dict:
    if isinstance(exc, ApplicationError):
        return {"code": exc.code, "message": exc.message, "retryable": exc.retryable}
    return {"code": "internal_error", "message": f"Unexpected error: {type(exc).__name__}", "retryable": True}
