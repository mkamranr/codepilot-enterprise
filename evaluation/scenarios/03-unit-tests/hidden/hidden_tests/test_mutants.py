"""Mutation check: the agent's tests must pass on the real slugify and fail on each mutant."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = (ROOT / "textutils" / "slugify.py").read_text(encoding="utf-8")
MUTANTS = {
    "keeps_case": ("ascii_text.lower()", "ascii_text"),
    "no_accent_folding": ('.encode("ascii", "ignore").decode("ascii")', ""),
    "trailing_hyphen": ('return slug.rstrip("-")', "return slug"),
    "ignores_max_length": ('"-".join(words)[:max_length]', '"-".join(words)'),
    "underscore_joiner": ('"-".join(words)', '"_".join(words)'),
    "no_empty_check": ("    if not words:\n        raise ValueError(\"text has no letters or digits\")\n", ""),
    "no_length_check": ("    if max_length < 1:\n        raise ValueError(\"max_length must be positive\")\n", ""),
}


def run_agent_tests(tmp_path: Path, source: str) -> int:
    work = tmp_path / "work"
    shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns("hidden_tests", "__pycache__", ".codepilot"))
    (work / "textutils" / "slugify.py").write_text(source, encoding="utf-8")
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           "tests/test_slugify.py"], cwd=work, capture_output=True).returncode


def test_agent_tests_exist():
    assert (ROOT / "tests" / "test_slugify.py").is_file()


def test_implementation_unchanged():
    assert "def slugify(text: str, max_length: int = 50) -> str:" in ORIGINAL


def test_agent_tests_pass_on_original(tmp_path):
    assert run_agent_tests(tmp_path, ORIGINAL) == 0


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_agent_tests_kill_mutant(tmp_path, name):
    old, new = MUTANTS[name]
    assert old in ORIGINAL, f"mutant {name} does not apply"
    assert run_agent_tests(tmp_path, ORIGINAL.replace(old, new, 1)) != 0, f"tests did not detect {name}"
