"""Security gates inside the workflow: secret scanning of generated code and of everything about to be committed,
and the "approval" network policy for sandbox runs."""

import uuid

from sqlalchemy import select, update

from app.config import get_settings
from app.database.models import AuditLog, CodeChange, ExecutionProfile, Policy, TaskApproval, TaskEvent
from app.workflows.runner import run_workflow
from tests.api.test_tasks import create
from tests.workflows.conftest import DEFAULT_RESPONSES
from tests.workflows.test_engineering_workflow import decide, get_task, pending_approval

LEAK = 'DEPLOY_TOKEN = "glpat-' + "Zx81Qw" * 4 + '"'


async def _events(sf, tid) -> list[TaskEvent]:
    async with sf() as db:
        return list((await db.execute(select(TaskEvent).where(TaskEvent.task_id == uuid.UUID(tid))
                                      .order_by(TaskEvent.sequence))).scalars())


async def test_generated_code_with_a_secret_is_rejected(authed, session_factory, fake_llm, fake_gitlab, sandbox,
                                                        make_deps):
    out = DEFAULT_RESPONSES["CodingOutput"]
    fake_llm.responses["CodingOutput"] = {**out, "changes": out["changes"] + [
        {"path": "billing/deploy.py", "action": "create", "explanation": "Deploy helper.",
         "content": f"{LEAK}\n\ndef deploy():\n    return DEPLOY_TOKEN\n"}]}
    task = await create(authed, options={"execution_mode": "autonomous"})
    await run_workflow(task["id"], None, make_deps())
    async with session_factory() as db:
        files = {c.file_path for c in (await db.execute(select(CodeChange))).scalars()}
    assert "billing/deploy.py" not in files and "billing/discounts.py" in files
    rejected = [e for e in await _events(session_factory, task["id"]) if e.event_type == "code.change_rejected"]
    assert rejected and "gitlab_token" in rejected[0].message and "Zx81Qw" not in rejected[0].message


async def test_commit_gate_blocks_secrets_that_reach_the_workspace(authed, app, session_factory, fake_llm,
                                                                   fake_gitlab, sandbox, make_deps):
    task = await create(authed)
    tid = task["id"]
    assert await run_workflow(tid, None, make_deps()) == "interrupted"  # plan approval
    payload = await decide(authed, app, (await pending_approval(session_factory, tid)).id)
    assert await run_workflow(tid, payload, make_deps()) == "interrupted"  # MR approval
    assert (await get_task(session_factory, tid)).status == "awaiting_mr_approval"

    # something (a test run, a later edit) left a credential in the work tree
    work = get_settings().repository_data_dir / "tasks" / tid / "work" / "billing" / "discounts.py"
    work.write_text(work.read_text(encoding="utf-8") + f"\n{LEAK}\n", encoding="utf-8")

    payload = await decide(authed, app, (await pending_approval(session_factory, tid)).id)
    await run_workflow(tid, payload, make_deps())
    t = await get_task(session_factory, tid)
    assert t.status == "failed" and t.error["code"] == "secret_detected", t.error
    assert not fake_gitlab.commits and not fake_gitlab.mrs  # nothing left the sandbox
    events = [e.event_type for e in await _events(session_factory, tid)]
    assert "security.secret_detected" in events
    async with session_factory() as db:
        audit = (await db.execute(select(AuditLog).where(AuditLog.action == "security.secret_detected"))).scalar_one()
    assert audit.outcome == "denied" and audit.metadata_["findings"][0]["file"] == "billing/discounts.py"
    assert "Zx81Qw" * 4 not in str(audit.metadata_)


async def test_network_approval_policy_requires_a_human_for_networked_runs(authed, session_factory, fake_llm,
                                                                           fake_gitlab, sandbox, make_deps):
    async with session_factory() as db:
        await db.execute(update(ExecutionProfile).values(network_policy="bridge"))
        pol = (await db.execute(select(Policy).where(Policy.kind == "security", Policy.project_id.is_(None)))
               ).scalar_one()
        pol.settings = {**pol.settings, "network_access_policy": "approval"}
        await db.commit()
    task = await create(authed, options={"execution_mode": "autonomous"})
    assert await run_workflow(task["id"], None, make_deps()) == "interrupted"
    async with session_factory() as db:
        a = (await db.execute(select(TaskApproval).where(TaskApproval.task_id == uuid.UUID(task["id"])))).scalar_one()
    assert a.approval_type == "sensitive_command"
    assert all("network access" in c["reason"] for c in a.payload["commands"])
    assert not sandbox.requests  # nothing ran before the decision
