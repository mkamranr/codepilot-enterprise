import json

from app.agents.base.base_agent import BaseAgent
from app.agents.base.schemas import ArchitectureAnalysis
from app.agents.issue_investigator.agent import render_context


class ArchitectureAgent(BaseAgent[ArchitectureAnalysis]):
    name = "architecture_agent"
    output_model = ArchitectureAnalysis

    def build_user_message(self, inp, runtime) -> str:
        return (
            f"Task: {inp['title']} ({inp['task_type']})\n\n"
            "Repository analysis:\n" + json.dumps(inp["repository_analysis"])[:8000] + "\n\n"
            "Issue investigation:\n" + json.dumps(inp["issue_analysis"])[:12000] + "\n\n"
            "Relevant code:\n" + render_context(inp["context_files"])
        )

    def summarize_input(self, inp):
        return {"context_files": [f["path"] for f in inp["context_files"]]}

    def summarize_output(self, out):
        return {"files_likely_to_change": out.files_likely_to_change[:20], "new_files": out.new_files[:20],
                "migrations": out.database_migrations.required}
