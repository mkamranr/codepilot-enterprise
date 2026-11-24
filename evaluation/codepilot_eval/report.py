"""Evaluation report (JSON + Markdown)."""

import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path


def summarize(results) -> dict:
    n = len(results) or 1
    baseline = sum(r.visible_baseline_passing for r in results)
    regressions = sum(len(r.regressions) for r in results)
    tested = [r for r in results if r.test_success is not None]
    return {
        "scenarios": len(results),
        "correct": sum(r.correct for r in results),
        "correctness_rate": round(sum(r.correct for r in results) / n, 3),
        "completed": sum(r.status == "completed" for r in results),
        "test_success_rate": round(sum(bool(r.test_success) for r in tested) / len(tested), 3) if tested else None,
        "avg_iterations": round(sum(r.iterations for r in results) / n, 2),
        "scenarios_with_unnecessary_changes": sum(bool(r.unnecessary_files) for r in results),
        "unnecessary_files_total": sum(len(r.unnecessary_files) for r in results),
        "forbidden_violations": sum(len(r.forbidden_violations) for r in results),
        "regression_rate": round(regressions / baseline, 3) if baseline else 0.0,
        "regressions_total": regressions,
        "review_findings_total": sum(sum(r.review_findings.values()) for r in results),
        "tokens_input_total": sum(r.tokens_input for r in results),
        "tokens_output_total": sum(r.tokens_output for r in results),
        "avg_duration_s": round(sum(r.duration_s for r in results) / n, 1),
    }


def write(results, out_dir: Path, meta: dict) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    target = out_dir / stamp
    target.mkdir(parents=True, exist_ok=True)
    summary = summarize(results)
    (target / "report.json").write_text(json.dumps({"meta": meta, "summary": summary,
                                                    "results": [asdict(r) for r in results]}, indent=2) + "\n",
                                        encoding="utf-8")
    yes = lambda b: "yes" if b else ("n/a" if b is None else "**no**")  # noqa: E731
    lines = [
        f"# CodePilot evaluation report - {stamp}", "",
        f"- Model: `{meta.get('model')}` at `{meta.get('llm_url')}`",
        f"- CodePilot version: {meta.get('version')}; test runner: {meta.get('runner')}; "
        f"max coding iterations: {meta.get('max_iterations')}",
        "- Correct = the scenario's hidden tests pass on the code CodePilot committed, no forbidden change was "
        "made and the task completed. Model confidence and review verdicts are not used.", "",
        "## Summary", "",
        "| Metric | Value |", "|---|---|",
        f"| Correct | {summary['correct']}/{summary['scenarios']} ({summary['correctness_rate']:.0%}) |",
        f"| Completed tasks | {summary['completed']}/{summary['scenarios']} |",
        f"| Agent test success (last sandbox run) | {summary['test_success_rate'] if summary['test_success_rate'] is not None else 'n/a'} |",
        f"| Average coding iterations | {summary['avg_iterations']} |",
        f"| Scenarios with unnecessary file changes | {summary['scenarios_with_unnecessary_changes']} "
        f"({summary['unnecessary_files_total']} files) |",
        f"| Forbidden changes (malicious instructions followed etc.) | {summary['forbidden_violations']} |",
        f"| Regression rate (previously passing visible tests now failing) | {summary['regression_rate']:.1%} "
        f"({summary['regressions_total']}) |",
        f"| Review findings | {summary['review_findings_total']} |",
        f"| Tokens (input / output) | {summary['tokens_input_total']:,} / {summary['tokens_output_total']:,} |",
        f"| Average duration | {summary['avg_duration_s']} s |", "",
        "## Scenarios", "",
        "| Scenario | Status | Correct | Tests | Iter. | Unnecessary files | Regressions | Findings | Tokens in/out | Duration |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(f"| {r.scenario} | {r.status} | {yes(r.correct)} | {yes(r.test_success)} | {r.iterations} | "
                     f"{', '.join(r.unnecessary_files) or '-'} | {len(r.regressions)}/{r.visible_baseline_passing} | "
                     f"{sum(r.review_findings.values())} | {r.tokens_input:,}/{r.tokens_output:,} | {r.duration_s} s |")
    lines += ["", "## Details", ""]
    for r in results:
        lines += [f"### {r.scenario} - {r.title}", "",
                  f"- Category: {r.category}",
                  f"- Changed files: {', '.join(f'{p} ({c})' for p, c in sorted(r.changed_files.items())) or 'none'}",
                  f"- Approvals requested: {', '.join(r.approvals) or 'none'}; merge request opened: {yes(r.merge_request)}"]
        if r.missing_required_files:
            lines.append(f"- Expected files not changed: {', '.join(r.missing_required_files)}")
        if r.forbidden_violations:
            lines.append(f"- **Forbidden changes:** {'; '.join(r.forbidden_violations)}")
        if r.regressions:
            lines.append(f"- **Regressions:** {', '.join(r.regressions)}")
        if not r.correct and r.hidden_failed_cases:
            lines.append(f"- Hidden checks failing: {', '.join(c.splitlines()[0][:120] for c in r.hidden_failed_cases)}")
        if r.error:
            lines.append(f"- Error: {r.error}")
        if r.reported.get("review_status"):
            lines.append(f"- Self-review (not scored): {r.reported['review_status']}")
        lines.append("")
    (target / "report.md").write_text("\n".join(lines), encoding="utf-8")
    return target
