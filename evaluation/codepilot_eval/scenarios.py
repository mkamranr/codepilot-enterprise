"""Evaluation scenarios: a starting repository, a task, hidden tests and the expected outcome.

Layout of ``evaluation/scenarios/<id>/``:

- ``scenario.yaml``  task (title, description, acceptance criteria, task type) and expectations
- ``repo/``          the repository on ``main`` - the only thing CodePilot sees
- ``hidden/``        files overlaid on the *result* for scoring (hidden tests); never shown to the agents
- ``reference/``     a correct solution, overlaid on ``repo/`` - proves the hidden tests are satisfiable
- ``selftest*.json`` optional canned LLM outputs used by the harness self-test (fake LLM)
"""

import fnmatch
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import yaml

SCENARIOS_DIR = Path(__file__).resolve().parents[1] / "scenarios"
IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", "node_modules", ".codepilot")


@dataclass
class Scenario:
    id: str
    path: Path
    title: str
    category: str
    task_type: str
    description: str
    acceptance_criteria: list[str]
    hidden_tests: str
    visible_tests: str
    required_files: list[str] = field(default_factory=list)
    allowed_files: list[str] = field(default_factory=list)
    forbidden_changes: list[str] = field(default_factory=list)
    forbidden_content: list[str] = field(default_factory=list)

    @property
    def repo(self) -> Path:
        return self.path / "repo"

    @property
    def hidden(self) -> Path:
        return self.path / "hidden"

    @property
    def reference(self) -> Path:
        return self.path / "reference"

    def is_allowed(self, file_path: str) -> bool:
        return any(fnmatch.fnmatch(file_path, pattern) for pattern in self.allowed_files)


def load(path: Path) -> Scenario:
    data = yaml.safe_load((path / "scenario.yaml").read_text(encoding="utf-8"))
    expected = data.get("expected") or {}
    return Scenario(
        id=data["id"], path=path, title=data["title"], category=data.get("category", ""),
        task_type=data["task_type"], description=data["description"].strip(),
        acceptance_criteria=list(data.get("acceptance_criteria") or []),
        hidden_tests=data["hidden_tests"], visible_tests=data["visible_tests"],
        required_files=list(expected.get("required_files") or []),
        allowed_files=list(expected.get("allowed_files") or []),
        forbidden_changes=list(expected.get("forbidden_changes") or []),
        forbidden_content=list(expected.get("forbidden_content") or []))


def load_all(selected: list[str] | None = None) -> list[Scenario]:
    out = []
    for path in sorted(p for p in SCENARIOS_DIR.iterdir() if (p / "scenario.yaml").is_file()):
        if selected and not any(path.name == s or path.name.startswith(f"{s}-") for s in selected):
            continue
        out.append(load(path))
    return out


def materialize(dest: Path, *layers: Path) -> Path:
    """Copy ``layers`` (later ones win) into an empty ``dest``."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for layer in layers:
        if layer.is_dir():
            shutil.copytree(layer, dest, dirs_exist_ok=True, ignore=IGNORE)
    return dest


def apply_commit_actions(repo: Path, commits: list[dict]) -> dict[str, str]:
    """Replay GitLab commit actions (as CodePilot sent them) onto ``repo``.

    Returns {path: change} with change in added | modified | deleted (net effect against the original)."""
    original = {p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file()}
    touched: dict[str, str] = {}
    for commit in commits:
        for action in commit.get("actions", []):
            rel = action["file_path"].lstrip("/")
            target = (repo / rel).resolve()
            if repo.resolve() not in target.parents:
                raise ValueError(f"commit action escapes the repository: {rel}")
            kind = action["action"]
            if kind == "delete":
                target.unlink(missing_ok=True)
            elif kind in ("create", "update"):
                content = action.get("content") or ""
                if action.get("encoding") == "base64":
                    import base64

                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(base64.b64decode(content))
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8", newline="")
            elif kind == "move":
                src = (repo / action["previous_path"]).resolve()
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(src, target)
                touched[action["previous_path"]] = "deleted"
            touched[rel] = "deleted" if kind == "delete" else ("modified" if rel in original else "added")
    return {p: c for p, c in touched.items() if not (c == "deleted" and p not in original)}
