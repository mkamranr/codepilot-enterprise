"""Deterministic supervisor: all routing decisions are code, never an LLM (spec §7.1).

Loops are bounded by workflow policy (max coding iterations, max review cycles); when a budget is exhausted
the workflow asks a human (intervention approval) instead of looping forever or silently failing.
"""

from app.workflows.state import EngineeringTaskState

END_STOPPED = "finish_stopped"


def _route(state: EngineeringTaskState, mapping: dict[str, str], default: str) -> str:
    return mapping.get(state.get("route") or "", default)


def after_plan_approval(state: EngineeringTaskState) -> str:
    return _route(state, {"approved": "modification_approval", "revise": "planning"}, END_STOPPED)


def after_modification_approval(state: EngineeringTaskState) -> str:
    return _route(state, {"approved": "create_branch"}, END_STOPPED)


def after_change_approval(state: EngineeringTaskState) -> str:
    return _route(state, {"approved": "test_planning", "revise": "coding"}, END_STOPPED)


def _budget_left(state: EngineeringTaskState) -> bool:
    settings = state.get("settings") or {}
    limit = int(settings.get("max_coding_iterations", 3)) + int(state.get("extra_iterations") or 0)
    return int(state.get("coding_iteration") or 0) < limit


def after_testing(state: EngineeringTaskState) -> str:
    if state.get("test_status") != "failed":
        return "review"
    if (state.get("test_results") or {}).get("environment_issue"):
        return "intervention"  # another coding iteration cannot fix a broken environment
    return "coding" if _budget_left(state) else "intervention"


def after_review(state: EngineeringTaskState) -> str:
    if state.get("review_verdict") != "changes_required":
        return "mr_approval"
    settings = state.get("settings") or {}
    cycles_ok = int(state.get("review_cycles") or 0) <= int(settings.get("max_review_cycles", 2))
    return "coding" if cycles_ok and _budget_left(state) else "intervention"


def after_intervention(state: EngineeringTaskState) -> str:
    return _route(state, {"proceed": "mr_approval", "retry": "coding"}, END_STOPPED)


def after_mr_approval(state: EngineeringTaskState) -> str:
    return _route(state, {"approved": "create_mr", "revise": "coding"}, END_STOPPED)
