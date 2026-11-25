from app.agents.base.base_agent import BaseAgent, untrusted
from app.agents.base.schemas import TestAnalysis


class TestingAgent(BaseAgent[TestAnalysis]):
    __test__ = False
    name = "testing_agent"
    output_model = TestAnalysis

    def build_user_message(self, inp, runtime) -> str:
        parts = []
        for r in inp["results"]:
            failed = "\n".join(f"- {c['name']}: {c.get('message') or ''}\n{(c.get('details') or '')[:3000]}"
                               for c in r.get("cases", []) if c["status"] in ("failed", "error"))
            header = (f"Command: {r['command']} (kind={r['kind']}) -> status={r['status']} exit={r['exit_code']} "
                      f"passed={r['passed']} failed={r['failed']} skipped={r['skipped']}")
            parts.append(header + "\n" + untrusted("sandbox-output", (failed + "\n" + r["output"][-12000:]).strip(),
                                                    16000))
        note = ""
        if any(r["kind"] == "dependencies" and r["status"] != "passed" for r in inp["results"]):
            note = ("Note: kind=dependencies is the dependency installation step. It failed, so the tests did not "
                    "run. Unless the change itself broke a dependency manifest, this is an environment issue.\n\n")
        return (f"Task: {inp['title']}\nChanged files: {', '.join(inp['changed_files'])}\n\n{note}"
                f"Sandbox network access: {inp.get('network', 'disabled')}\n\n"
                "Sandbox results:\n" + "\n\n".join(parts))

    def summarize_input(self, inp):
        return {"commands": [r["command"] for r in inp["results"]]}

    def summarize_output(self, out):
        return {"next": out.recommended_next_action, "source": out.failure_source, "failures": len(out.failures)}
