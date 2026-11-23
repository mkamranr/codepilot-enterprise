import json

from app.agents.base.base_agent import BaseAgent, untrusted
from app.agents.base.schemas import RepositoryAnalysis


class RepositoryAnalyzerAgent(BaseAgent[RepositoryAnalysis]):
    name = "repository_analyzer"
    output_model = RepositoryAnalysis

    def build_user_message(self, inp, runtime) -> str:
        snap = inp["snapshot"]
        manifests = "\n\n".join(f"--- {p} ---\n{c}" for p, c in snap["manifests"].items())
        symbols = "\n".join(f"{p}: {', '.join(s[:15])}" for p, s in list(snap["symbols"].items())[:80])
        return (
            f"Repository: {inp['project']} (branch {inp['branch']})\n"
            f"Language statistics (files): {json.dumps(snap['languages'])}\n"
            f"Test files detected: {len(snap['test_files'])}\n\n"
            "Directory outline:\n" + untrusted("repository-outline", "\n".join(snap["outline"])) + "\n\n"
            "Manifest and configuration files:\n" + untrusted("repository-manifests", manifests, 30_000) + "\n\n"
            "Extracted symbols:\n" + untrusted("repository-symbols", symbols, 20_000)
        )

    def summarize_input(self, inp):
        snap = inp["snapshot"]
        return {"outline_entries": len(snap["outline"]), "manifests": list(snap["manifests"])[:15]}

    def summarize_output(self, out):
        return {"project_type": out.project_type, "languages": out.languages, "frameworks": out.frameworks}
