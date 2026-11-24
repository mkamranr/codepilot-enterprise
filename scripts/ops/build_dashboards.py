"""Generate the provisioned Grafana dashboards (infrastructure/grafana/provisioning/dashboards/json/*.json).

    python scripts/ops/build_dashboards.py

Dashboards are code: edit the panel lists below and re-run instead of editing JSON by hand. A backend test checks
that every metric used here is actually exported by the application.
"""

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "infrastructure" / "grafana" / "provisioning" / "dashboards" / "json"
DS = {"type": "prometheus", "uid": "prometheus"}


class Board:
    def __init__(self, uid: str, title: str, description: str) -> None:
        self.uid, self.title, self.description = uid, title, description
        self.panels: list[dict] = []
        self.y = 0
        self.x = 0
        self.row_h = 0

    def _place(self, w: int, h: int) -> dict:
        if self.x + w > 24:
            self.x, self.y = 0, self.y + self.row_h
            self.row_h = 0
        pos = {"x": self.x, "y": self.y, "w": w, "h": h}
        self.x += w
        self.row_h = max(self.row_h, h)
        return pos

    def row(self, title: str) -> None:
        if self.x:
            self.x, self.y, self.row_h = 0, self.y + self.row_h, 0
        self.panels.append({"type": "row", "title": title, "collapsed": False, "id": len(self.panels) + 1,
                            "gridPos": {"x": 0, "y": self.y, "w": 24, "h": 1}, "panels": []})
        self.y += 1

    def stat(self, title: str, expr: str, *, unit: str = "short", w: int = 4, thresholds: list | None = None,
             description: str = "") -> None:
        steps = [{"color": "green", "value": None}] + [{"color": c, "value": v} for v, c in (thresholds or [])]
        self.panels.append({
            "type": "stat", "title": title, "description": description, "id": len(self.panels) + 1,
            "datasource": DS, "gridPos": self._place(w, 4),
            "targets": [{"refId": "A", "expr": expr, "datasource": DS}],
            "fieldConfig": {"defaults": {"unit": unit, "thresholds": {"mode": "absolute", "steps": steps}},
                            "overrides": []},
            "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                        "colorMode": "background", "graphMode": "none", "textMode": "value"},
        })

    def series(self, title: str, targets: list[tuple[str, str]], *, unit: str = "short", w: int = 12, h: int = 8,
               stack: bool = False, description: str = "") -> None:
        self.panels.append({
            "type": "timeseries", "title": title, "description": description, "id": len(self.panels) + 1,
            "datasource": DS, "gridPos": self._place(w, h),
            "targets": [{"refId": chr(65 + i), "expr": e, "legendFormat": legend, "datasource": DS}
                        for i, (e, legend) in enumerate(targets)],
            "fieldConfig": {"defaults": {"unit": unit, "custom": {
                "lineWidth": 2, "fillOpacity": 15 if stack else 5,
                "stacking": {"mode": "normal" if stack else "none", "group": "A"}}}, "overrides": []},
            "options": {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}},
        })

    def table(self, title: str, expr: str, *, w: int = 12, h: int = 8) -> None:
        self.panels.append({
            "type": "table", "title": title, "id": len(self.panels) + 1, "datasource": DS,
            "gridPos": self._place(w, h),
            "targets": [{"refId": "A", "expr": expr, "format": "table", "instant": True, "datasource": DS}],
            "transformations": [{"id": "organize", "options": {"excludeByName": {"Time": True, "__name__": True,
                                                                                   "job": True, "instance": True}}}],
        })

    def json(self) -> dict:
        return {"uid": self.uid, "title": self.title, "description": self.description, "tags": ["codepilot"],
                "timezone": "browser", "schemaVersion": 39, "version": 1, "editable": True, "refresh": "30s",
                "time": {"from": "now-6h", "to": "now"}, "panels": self.panels,
                "templating": {"list": []}, "annotations": {"list": []}}


REQ = "codepilot_http_request_duration_seconds"
NOT_STREAM = 'route!~".*stream.*"'


def overview() -> Board:
    b = Board("codepilot-overview", "CodePilot - Overview", "Service health, API traffic, tasks, queues and approvals.")
    b.row("Health")
    b.stat("API up", 'up{job="codepilot-backend"}', thresholds=[(0, "red"), (1, "green")])
    b.stat("Required dependencies down", 'count(codepilot_dependency_up{required="true"} == 0) or vector(0)',
           thresholds=[(1, "red")])
    b.stat("Stalled tasks", "codepilot_tasks_stalled", thresholds=[(1, "orange")])
    b.stat("Pending approvals", "sum(codepilot_approvals_pending) or vector(0)", thresholds=[(10, "orange")])
    b.stat("Active sessions", "codepilot_active_sessions")
    b.stat("5xx rate", f'sum(rate({REQ}_count{{status=~"5.."}}[5m])) / clamp_min(sum(rate({REQ}_count[5m])), 1e-9)',
           unit="percentunit", thresholds=[(0.01, "orange"), (0.05, "red")])
    b.row("API")
    b.series("Requests per second by status", [(f'sum by (status) (rate({REQ}_count[5m]))', "{{status}}")],
             unit="reqps", stack=True)
    b.series("Latency (excluding live streams)", [
        (f"histogram_quantile(0.50, sum by (le) (rate({REQ}_bucket{{{NOT_STREAM}}}[5m])))", "p50"),
        (f"histogram_quantile(0.95, sum by (le) (rate({REQ}_bucket{{{NOT_STREAM}}}[5m])))", "p95"),
        (f"histogram_quantile(0.99, sum by (le) (rate({REQ}_bucket{{{NOT_STREAM}}}[5m])))", "p99")], unit="s")
    b.table("Slowest routes (p95, 1h)",
            f"topk(10, histogram_quantile(0.95, sum by (le, route) (rate({REQ}_bucket{{{NOT_STREAM}}}[1h]))))")
    b.series("Errors by route", [(f'sum by (route) (rate({REQ}_count{{status=~"5.."}}[5m]))', "{{route}}")],
             unit="reqps")
    b.row("Tasks and queues")
    b.series("Tasks by status", [("codepilot_tasks", "{{status}}")], stack=True)
    b.series("Queue length", [("codepilot_queue_length", "{{queue}}")])
    b.series("Pending approvals by type", [("codepilot_approvals_pending", "{{type}}")], stack=True)
    b.series("Oldest pending approval / worker heartbeat age", [
        ("codepilot_approval_oldest_pending_seconds", "oldest approval"),
        ("codepilot_task_heartbeat_age_seconds", "oldest heartbeat")], unit="s")
    b.row("Dependencies")
    b.table("Dependency status (1 = ok)", "codepilot_dependency_up", w=24, h=7)
    return b


def agents() -> Board:
    b = Board("codepilot-agents", "CodePilot - Agents, LLM and sandbox",
              "Agent executions, token use and duration (rolling 1 h), sandbox runs and repository indexing.")
    b.row("Last hour")
    b.stat("Agent executions", "sum(codepilot_agent_executions_1h) or vector(0)")
    b.stat("Failed agent executions", 'sum(codepilot_agent_executions_1h{status="failed"}) or vector(0)',
           thresholds=[(1, "orange"), (5, "red")])
    b.stat("Input tokens", 'sum(codepilot_agent_tokens_1h{direction="input"}) or vector(0)')
    b.stat("Output tokens", 'sum(codepilot_agent_tokens_1h{direction="output"}) or vector(0)')
    b.stat("Sandbox runs", "sum(codepilot_sandbox_runs_1h) or vector(0)")
    b.stat("Avg sandbox run", "codepilot_sandbox_duration_seconds_avg_1h", unit="s")
    b.row("Agents")
    b.series("Executions by agent and status", [("codepilot_agent_executions_1h", "{{agent}} {{status}}")])
    b.series("Tokens by agent", [("sum by (agent) (codepilot_agent_tokens_1h)", "{{agent}}")], stack=True)
    b.series("Average duration by agent", [("codepilot_agent_duration_seconds_avg_1h", "{{agent}}")], unit="s")
    b.table("Failures by agent (1h)", 'codepilot_agent_executions_1h{status="failed"} > 0')
    b.row("Sandbox and indexing")
    b.series("Sandbox runs by status", [("codepilot_sandbox_runs_1h", "{{status}}")], stack=True)
    b.series("Index runs (24h) by status", [("codepilot_index_runs_24h", "{{status}}")], stack=True)
    return b


def security() -> Board:
    b = Board("codepilot-security", "CodePilot - Security",
              "Failed sign-ins, lockouts, denied requests, rate limits and secrets blocked before commit.")
    b.row("Last 24 hours")
    for title, event, warn in (("Failed sign-ins", "auth.login_failed", 20),
                               ("Account lockouts", "auth.account_locked", 1),
                               ("Permission denials", "security.permission_denied", 20),
                               ("CSRF rejections", "security.csrf_failed", 5),
                               ("Rate-limited", "security.rate_limited", 100)):
        b.stat(title, f'sum(increase(codepilot_security_events_total{{event="{event}"}}[24h])) or vector(0)',
               thresholds=[(warn, "orange")])
    b.stat("Secrets blocked", "codepilot_secrets_blocked_24h", thresholds=[(1, "orange")],
           description="Commits stopped by secret scanning (from the audit log).")
    b.row("Trends")
    b.series("Security events per minute", [
        ('sum by (event) (rate(codepilot_security_events_total[5m])) * 60', "{{event}}")], w=24)
    b.series("Responses 401/403/429", [(f'sum by (status) (rate({REQ}_count{{status=~"401|403|429"}}[5m]))',
                                        "{{status}}")], unit="reqps", w=24)
    return b


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for board in (overview(), agents(), security()):
        (OUT / f"{board.uid}.json").write_text(json.dumps(board.json(), indent=1) + "\n", encoding="utf-8")
        print(f"wrote {board.uid}.json ({len(board.panels)} panels)")


if __name__ == "__main__":
    main()
