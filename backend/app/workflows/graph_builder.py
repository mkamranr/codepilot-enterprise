"""Builds the engineering-task LangGraph (spec §8)."""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app.workflows import routing
from app.workflows.nodes import WorkflowNodes
from app.workflows.state import EngineeringTaskState

LINEAR = [
    ("initialize", "repository_analysis"),
    ("repository_analysis", "issue_investigation"),
    ("issue_investigation", "architecture"),
    ("architecture", "planning"),
    ("planning", "plan_approval"),
    ("create_branch", "coding"),
    ("coding", "change_approval"),
    ("test_planning", "command_approval"),
    ("command_approval", "testing"),
    ("create_mr", "finalize"),
]

CONDITIONAL = {
    "plan_approval": (routing.after_plan_approval, ["modification_approval", "planning", routing.END_STOPPED]),
    "modification_approval": (routing.after_modification_approval, ["create_branch", routing.END_STOPPED]),
    "change_approval": (routing.after_change_approval, ["test_planning", "coding", routing.END_STOPPED]),
    "testing": (routing.after_testing, ["review", "coding", "intervention"]),
    "review": (routing.after_review, ["mr_approval", "coding", "intervention"]),
    "intervention": (routing.after_intervention, ["mr_approval", "coding", routing.END_STOPPED]),
    "mr_approval": (routing.after_mr_approval, ["create_mr", "coding", routing.END_STOPPED]),
}

NODE_NAMES = ["initialize", "repository_analysis", "issue_investigation", "architecture", "planning",
              "plan_approval", "modification_approval", "create_branch", "coding", "change_approval",
              "test_planning", "command_approval", "testing", "review", "intervention", "mr_approval",
              "create_mr", "finalize", "finish_stopped"]


def build_graph(nodes: WorkflowNodes, checkpointer: BaseCheckpointSaver | None):
    g = StateGraph(EngineeringTaskState)
    for name in NODE_NAMES:
        g.add_node(name, getattr(nodes, name))
    g.add_edge(START, "initialize")
    for a, b in LINEAR:
        g.add_edge(a, b)
    for name, (fn, targets) in CONDITIONAL.items():
        g.add_conditional_edges(name, fn, {t: t for t in targets})
    g.add_edge("finalize", END)
    g.add_edge("finish_stopped", END)
    return g.compile(checkpointer=checkpointer)
