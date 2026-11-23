"""Parses test results: JUnit XML (preferred) with a textual summary fallback."""

import re
from pathlib import Path

from defusedxml import ElementTree

from app.modules.execution.schemas import TestCase

MAX_XML_BYTES = 5_000_000


def parse_junit(xml_text: str) -> list[TestCase]:
    root = ElementTree.fromstring(xml_text)
    cases: list[TestCase] = []
    for tc in root.iter("testcase"):
        status, message, details = "passed", None, None
        for tag in ("failure", "error", "skipped"):
            el = tc.find(tag)
            if el is not None:
                status = {"failure": "failed", "error": "error", "skipped": "skipped"}[tag]
                message = (el.get("message") or "")[:1000] or None
                details = (el.text or "")[:8000] or None
                break
        try:
            dur = int(float(tc.get("time") or 0) * 1000)
        except ValueError:
            dur = 0
        cases.append(TestCase(name=tc.get("name") or "?", classname=tc.get("classname"), status=status,
                              duration_ms=dur, message=message, details=details))
    return cases


def collect_junit(report_dir: Path) -> list[TestCase]:
    """The report dir is writable by untrusted code inside the container: never follow symlinks out of it."""
    cases: list[TestCase] = []
    if report_dir.is_symlink() or not report_dir.is_dir():
        return cases
    real_dir = report_dir.resolve()
    for f in sorted(report_dir.glob("*.xml")):
        if f.is_symlink() or not f.is_file() or f.resolve().parent != real_dir or f.stat().st_size > MAX_XML_BYTES:
            continue
        try:
            cases.extend(parse_junit(f.read_text(encoding="utf-8", errors="replace")))
        except Exception:  # noqa: S112 - malformed report: fall back to the text summary
            continue
    return cases


_PYTEST = re.compile(r"(\d+) (passed|failed|skipped|errors?|error)")
_JEST = re.compile(r"Tests:\s+(?:(\d+) failed, )?(?:(\d+) skipped, )?(?:(\d+) passed, )?(\d+) total")


def summarize_text(output: str) -> dict[str, int]:
    counts = {"passed": 0, "failed": 0, "skipped": 0}
    tail = output[-5000:]
    m = _JEST.search(tail)
    if m:
        counts["failed"] = int(m.group(1) or 0)
        counts["skipped"] = int(m.group(2) or 0)
        counts["passed"] = int(m.group(3) or 0)
        return counts
    for n, word in _PYTEST.findall(tail):
        key = "failed" if word.startswith("error") or word == "failed" else word
        counts[key] = counts.get(key, 0) + int(n)
    return counts


def totals(cases: list[TestCase], output: str) -> dict[str, int]:
    if cases:
        return {"passed": sum(c.status == "passed" for c in cases),
                "failed": sum(c.status in ("failed", "error") for c in cases),
                "skipped": sum(c.status == "skipped" for c in cases)}
    return summarize_text(output)
