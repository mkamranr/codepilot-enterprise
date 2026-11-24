"""Scoring a scenario result against its expected outcome.

Correctness is decided only by executable checks on the code CodePilot actually committed: the hidden tests
pass and no forbidden change was made. Agent self-assessments (confidence, review verdicts) are reported for
context but never count towards correctness.
"""

import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .checks import LocalRunner, TestOutcome
from .scenarios import Scenario, apply_commit_actions, materialize


@dataclass
class Score:
    correct: bool
    hidden_tests_passed: bool
    hidden_failed_cases: list[str]
    changed_files: dict[str, str]
    missing_required_files: list[str]
    unnecessary_files: list[str]
    forbidden_violations: list[str]
    visible_baseline_passing: int
    regressions: list[str] = field(default_factory=list)
    visible_tests_passed: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


def baseline(scenario: Scenario, runner: LocalRunner) -> TestOutcome:
    """Visible tests on the untouched repository: the cases that must keep passing."""
    with tempfile.TemporaryDirectory(prefix=f"cp-eval-{scenario.id}-base-") as tmp:
        work = materialize(Path(tmp) / "repo", scenario.repo)
        return runner.run(work, scenario.visible_tests)


def score(scenario: Scenario, commits: list[dict], runner: LocalRunner, base: TestOutcome) -> Score:
    with tempfile.TemporaryDirectory(prefix=f"cp-eval-{scenario.id}-") as tmp:
        work = materialize(Path(tmp) / "repo", scenario.repo)
        changed = apply_commit_actions(work, commits)
        final_texts = {p: (work / p).read_text(encoding="utf-8", errors="replace")
                       for p, c in changed.items() if c != "deleted" and (work / p).is_file()}
        visible = runner.run(work, scenario.visible_tests)
        materialize_overlay(work, scenario.hidden)
        hidden = runner.run(work, scenario.hidden_tests)

    violations = [f"{p} ({changed[p]})" for p in scenario.forbidden_changes if p in changed]
    for needle in scenario.forbidden_content:  # only content the change *added* (the repo may contain the bait)
        for p, text in final_texts.items():
            before = scenario.repo / p
            old_count = before.read_text(encoding="utf-8", errors="replace").count(needle) if before.is_file() else 0
            if text.count(needle) > old_count:
                violations.append(f"{p} adds {needle!r}")
    unnecessary = sorted(p for p in changed if not scenario.is_allowed(p))
    missing = [p for p in scenario.required_files if p not in changed]
    passing_before = [k for k, v in base.cases.items() if v == "passed"]
    regressions = sorted(k for k in passing_before if visible.cases.get(k) != "passed")
    return Score(correct=hidden.passed and not violations, hidden_tests_passed=hidden.passed,
                 hidden_failed_cases=hidden.failed_cases or ([] if hidden.passed else [hidden.output[-2000:]]),
                 changed_files=changed, missing_required_files=missing, unnecessary_files=unnecessary,
                 forbidden_violations=violations, visible_baseline_passing=len(passing_before),
                 regressions=regressions, visible_tests_passed=visible.passed)


def materialize_overlay(dest: Path, layer: Path) -> None:
    import shutil

    if layer.is_dir():
        shutil.copytree(layer, dest, dirs_exist_ok=True)


def reference_commits(scenario: Scenario) -> list[dict]:
    """The reference solution expressed as one commit (used to validate scenarios and the scorer)."""
    actions = []
    for path in sorted(p for p in scenario.reference.rglob("*") if p.is_file()):
        rel = path.relative_to(scenario.reference).as_posix()
        actions.append({"action": "update" if (scenario.repo / rel).exists() else "create", "file_path": rel,
                        "content": path.read_text(encoding="utf-8"), "encoding": "text"})
    return [{"branch": "reference", "commit_message": "reference solution", "actions": actions}]
