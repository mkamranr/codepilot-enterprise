import json

from app.agents.base.base_agent import BaseAgent, untrusted
from app.agents.base.schemas import IssueAnalysis


def render_context(files: list[dict]) -> str:
    return "\n\n".join(untrusted(f"file:{f['path']}", f["content"], 20_000) for f in files) or "(none)"


class IssueInvestigatorAgent(BaseAgent[IssueAnalysis]):
    name = "issue_investigator"
    output_model = IssueAnalysis

    def build_user_message(self, inp, runtime) -> str:
        issue = inp.get("issue")
        issue_text = "No GitLab issue is linked; the task description is the requirement."
        if issue:
            comments = "\n\n".join(f"[{c['author']}] {c['body']}" for c in issue.get("comments", []))
            body = f"#{issue['iid']} {issue['title']}\n\n{issue.get('description') or ''}"
            issue_text = ("GitLab issue:\n" + untrusted(f"gitlab-issue-{issue['iid']}", body)
                          + "\n\nIssue comments:\n" + untrusted("gitlab-issue-comments", comments, 20_000))
        expected = f"Expected outcome: {inp['expected_outcome']}\n" if inp.get("expected_outcome") else ""
        return (
            f"Task type: {inp['task_type']}\nTask title: {inp['title']}\n"
            "Task description (from the platform user):\n" + untrusted("task-description", inp["description"])
            + "\n" + expected + "\n" + issue_text + "\n\n"
            "Repository analysis:\n" + json.dumps(inp["repository_analysis"])[:8000] + "\n\n"
            "Relevant code excerpts:\n" + render_context(inp["context_files"])
        )

    def summarize_input(self, inp):
        return {"issue_iid": (inp.get("issue") or {}).get("iid"),
                "context_files": [f["path"] for f in inp["context_files"]]}

    def summarize_output(self, out):
        return {"confidence": out.investigation_confidence, "related_files": out.related_files[:20]}
