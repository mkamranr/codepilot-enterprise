import json

from app.agents.base.base_agent import BaseAgent, untrusted
from app.agents.base.schemas import ImplementationPlan
from app.agents.issue_investigator.agent import render_context


class PlanningAgent(BaseAgent[ImplementationPlan]):
    name = "planning_agent"
    output_model = ImplementationPlan

    def build_user_message(self, inp, runtime) -> str:
        msg = f"Task: {inp['title']} ({inp['task_type']})\n"
        if inp.get("acceptance_criteria"):
            msg += f"Acceptance criteria requested by the user: {json.dumps(inp['acceptance_criteria'])}\n"
        if inp.get("additional_instructions"):
            msg += "Additional engineering instructions from the user:\n" + untrusted(
                "user-instructions", inp["additional_instructions"]) + "\n"
        msg += ("\nIssue investigation:\n" + json.dumps(inp["issue_analysis"])[:10000]
                + "\n\nArchitecture analysis:\n" + json.dumps(inp["architecture_analysis"])[:10000]
                + "\n\nRelevant code:\n" + render_context(inp["context_files"]))
        if inp.get("previous_plan") and inp.get("feedback"):
            msg += ("\n\nThe previous plan was reviewed by a human who requested changes.\nPrevious plan:\n"
                    + json.dumps(inp["previous_plan"])[:10000]
                    + "\nReviewer feedback:\n" + untrusted("reviewer-feedback", inp["feedback"]))
        return msg

    def summarize_input(self, inp):
        return {"revision": bool(inp.get("feedback")), "context_files": [f["path"] for f in inp["context_files"]]}

    def summarize_output(self, out):
        return {"steps": len(out.steps), "summary": out.summary[:300]}
