import json

from app.agents.base.base_agent import BaseAgent, untrusted
from app.agents.base.schemas import ReviewOutput


class ReviewAgent(BaseAgent[ReviewOutput]):
    name = "review_agent"
    output_model = ReviewOutput

    def build_user_message(self, inp, runtime) -> str:
        return (
            f"Task: {inp['title']} ({inp['task_type']})\n\n"
            "Implementation plan:\n" + json.dumps(inp["plan"])[:8000] + "\n\n"
            f"Test results summary: {json.dumps(inp['test_summary'])}\n\n"
            "Unified diff to review:\n" + untrusted("diff", inp["diff"], 80_000)
        )

    def summarize_input(self, inp):
        return {"diff_chars": len(inp["diff"])}

    def summarize_output(self, out):
        return {"verdict": out.verdict, "findings": len(out.findings)}
