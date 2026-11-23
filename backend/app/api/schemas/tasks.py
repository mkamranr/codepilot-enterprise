from app.database.models import (
    AgentExecution,
    CodeChange,
    CodeReview,
    EngineeringTask,
    MergeRequest,
    TaskApproval,
    TaskEvent,
    TestRun,
)
from app.modules.engineering_tasks.lifecycle import STAGE_LABELS, STAGE_ORDER


def iso(dt):
    return dt.isoformat() if dt else None


def task_out(t: EngineeringTask, *, creator: str | None = None, pending: TaskApproval | None = None,
             mr: MergeRequest | None = None) -> dict:
    p = t.project
    return {
        "id": str(t.id), "title": t.title, "description": t.description, "task_type": t.task_type,
        "execution_mode": t.execution_mode, "status": t.status, "progress": t.progress,
        "current_stage": t.current_stage, "current_agent": t.current_agent,
        "project": {"id": str(p.id), "gitlab_project_id": p.gitlab_project_id, "name": p.name,
                    "path_with_namespace": p.path_with_namespace, "web_url": p.web_url},
        "issue": ({"iid": t.issue_iid, "title": t.issue_title, "web_url": t.issue_web_url}
                  if t.issue_iid is not None else None),
        "base_branch": t.base_branch, "working_branch": t.working_branch,
        "expected_outcome": t.expected_outcome, "additional_instructions": t.additional_instructions,
        "acceptance_criteria": t.acceptance_criteria or [],
        "settings": t.settings or {}, "summary": t.summary, "error": t.error,
        "stages": [{"key": s.value, "label": STAGE_LABELS[s],
                    **(t.stage_states or {}).get(s.value, {"status": "pending"})}
                   for s in STAGE_ORDER],
        "tokens": {"input": t.tokens_input_total, "output": t.tokens_output_total,
                   "budget": (t.settings or {}).get("max_token_budget")},
        "coding_iterations": t.coding_iterations,
        "cancel_requested": t.cancel_requested,
        "created_by": creator, "user_id": str(t.user_id),
        "created_at": iso(t.created_at), "updated_at": iso(t.updated_at), "queued_at": iso(t.queued_at),
        "execution_started_at": iso(t.execution_started_at), "execution_completed_at": iso(t.execution_completed_at),
        "last_event_sequence": t.event_seq,
        "pending_approval": approval_out(pending, include_task=False) if pending else None,
        "merge_request": mr_out(mr) if mr else None,
    }


def task_row(t: EngineeringTask, creator: str | None = None) -> dict:
    return {
        "id": str(t.id), "title": t.title, "task_type": t.task_type, "status": t.status, "progress": t.progress,
        "execution_mode": t.execution_mode, "current_agent": t.current_agent, "current_stage": t.current_stage,
        "project": {"id": str(t.project.id), "name": t.project.name,
                    "path_with_namespace": t.project.path_with_namespace,
                    "gitlab_project_id": t.project.gitlab_project_id},
        "issue_iid": t.issue_iid, "created_by": creator, "created_at": iso(t.created_at),
        "updated_at": iso(t.updated_at),
    }


def event_out(e: TaskEvent) -> dict:
    return {"id": str(e.id), "sequence": e.sequence, "task_id": str(e.task_id), "event": e.event_type,
            "level": e.level, "agent": e.agent, "stage": e.stage, "message": e.message, "data": e.data,
            "timestamp": iso(e.created_at)}


def approval_out(a: TaskApproval, include_task: bool = True, requester: str | None = None) -> dict:
    out = {"id": str(a.id), "task_id": str(a.task_id), "approval_type": a.approval_type, "status": a.status,
           "title": a.title, "priority": a.priority, "payload": a.payload, "comments": a.comments,
           "decision": a.decision_payload, "requested_at": iso(a.requested_at), "resolved_at": iso(a.resolved_at),
           "requested_by": requester}
    if include_task:
        out["task"] = {"id": str(a.task.id), "title": a.task.title, "status": a.task.status,
                       "project": a.task.project.path_with_namespace, "issue_iid": a.task.issue_iid}
    return out


def agent_exec_out(x: AgentExecution) -> dict:
    return {"id": str(x.id), "agent": x.agent_name, "stage": x.stage, "iteration": x.iteration,
            "model": x.model_identifier, "prompt_version": x.prompt_version, "status": x.status,
            "tokens_input": x.tokens_input, "tokens_output": x.tokens_output, "duration_ms": x.duration_ms,
            "retry_count": x.retry_count, "error": x.error, "output_summary": x.output_summary,
            "started_at": iso(x.started_at), "completed_at": iso(x.completed_at)}


def change_out(c: CodeChange, include_content: bool = False) -> dict:
    out = {"id": str(c.id), "iteration": c.iteration, "file_path": c.file_path, "change_type": c.change_type,
           "additions": c.additions, "deletions": c.deletions, "explanation": c.explanation}
    if include_content:
        out.update(original_content=c.original_content, new_content=c.new_content, diff=c.diff_content)
    return out


def test_run_out(r: TestRun) -> dict:
    return {"id": str(r.id), "iteration": r.iteration, "profile": r.execution_profile, "command": r.command,
            "kind": r.kind, "status": r.status, "exit_code": r.exit_code, "total": r.total_tests,
            "passed": r.passed, "failed": r.failed, "skipped": r.skipped, "duration_ms": r.duration_ms,
            "output": r.output, "cases": r.cases, "analysis": r.analysis, "created_at": iso(r.created_at)}


def review_out(r: CodeReview) -> dict:
    return {"id": str(r.id), "iteration": r.iteration, "status": r.status, "summary": r.summary,
            "counts": {"critical": r.critical_count, "high": r.high_count, "medium": r.medium_count,
                       "low": r.low_count, "info": r.info_count, "total": r.findings_count},
            "findings": [{"id": str(f.id), "severity": f.severity, "category": f.category, "confirmed": f.confirmed,
                          "file_path": f.file_path, "line_number": f.line_number, "title": f.title,
                          "description": f.description, "evidence": f.evidence, "recommendation": f.recommendation}
                         for f in r.findings],
            "created_at": iso(r.created_at)}


def mr_out(m: MergeRequest) -> dict:
    return {"id": str(m.id), "iid": m.gitlab_mr_iid, "title": m.title, "web_url": m.web_url, "state": m.state,
            "source_branch": m.source_branch, "target_branch": m.target_branch, "labels": m.labels,
            "description": m.description, "commit_sha": m.commit_sha, "created_at": iso(m.created_at)}
