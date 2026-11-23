import json

from app.agents.base.base_agent import BaseAgent, untrusted
from app.agents.base.schemas import CodingOutput


class CodingAgent(BaseAgent[CodingOutput]):
    name = "coding_agent"
    output_model = CodingOutput

    def build_user_message(self, inp, runtime) -> str:
        files = "\n\n".join(untrusted(f"file:{f['path']}", f["content"], 40_000) for f in inp["files"]) or "(none)"
        arch = {k: inp["architecture_analysis"].get(k) for k in ("proposed_solution", "files_likely_to_change",
                                                                   "new_files")}
        msg = (
            f"Task: {inp['title']} ({inp['task_type']})\nIteration: {inp['iteration']}\n\n"
            "Approved implementation plan:\n" + json.dumps(inp["plan"])[:15000] + "\n\n"
            "Architecture notes:\n" + json.dumps(arch)[:6000] + "\n\n"
            "Current content of relevant files (files not listed do not exist yet or were not loaded):\n" + files
        )
        if inp.get("changed_files"):
            msg += "\n\nFiles already changed in earlier iterations: " + ", ".join(inp["changed_files"])
        if inp.get("feedback"):
            msg += "\n\nThe previous iteration must be corrected. Feedback to address:\n" + untrusted(
                "iteration-feedback", inp["feedback"], 30_000)
        return msg

    def summarize_input(self, inp):
        return {"files": [f["path"] for f in inp["files"]], "iteration": inp["iteration"],
                "has_feedback": bool(inp.get("feedback"))}

    def summarize_output(self, out):
        return {"changes": [{"path": c.path, "action": c.action} for c in out.changes]}
