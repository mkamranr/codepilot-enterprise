"""Per-task repository workspace with a pristine ``base`` snapshot and a mutable ``work`` tree.

All file access by agents goes through ``Workspace`` which confines paths to the work tree, refuses
sensitive files and enforces size limits. No repository code is executed here.
"""

import difflib
import hashlib
import io
import shutil
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.config import get_settings
from app.core.exceptions import RepositoryError, ValidationError
from app.modules.approvals.policy_engine import SecurityPolicy

MAX_EXTRACT_FILES = 50_000


@dataclass
class FileChange:
    path: str
    change_type: str  # added | modified | deleted
    original: str | None
    new: str | None
    diff: str
    additions: int
    deletions: int


def sha256(text: str | None) -> str | None:
    return hashlib.sha256(text.encode()).hexdigest() if text is not None else None


class Workspace:
    def __init__(self, task_id: str, security: SecurityPolicy | None = None) -> None:
        self.task_id = task_id
        self.security = security or SecurityPolicy()
        self.root = get_settings().repository_data_dir / "tasks" / task_id
        self.base = self.root / "base"
        self.work = self.root / "work"
        self.committed = self.root / "committed"  # last state pushed to GitLab (for follow-up commits)

    @property
    def relative_work_path(self) -> str:
        return f"tasks/{self.task_id}/work"

    def exists(self) -> bool:
        return self.work.is_dir() and self.base.is_dir()

    # ------------------------------------------------------------------ setup
    def extract_archive(self, data: bytes) -> int:
        """Safely extract a GitLab ``archive.tar.gz`` (single top-level folder) into base/ and work/."""
        if self.root.exists():
            shutil.rmtree(self.root)
        count = safe_extract(data, self.base, self.security)
        shutil.copytree(self.base, self.work)
        return count

    # ------------------------------------------------------------------ guarded access
    def _resolve(self, rel: str, *, for_write: bool = False) -> Path:
        rel = rel.strip()
        while rel.startswith("./"):
            rel = rel[2:]
        pure = PurePosixPath(rel)
        if not rel or pure.is_absolute() or ".." in pure.parts or "\\" in rel or ":" in rel:
            raise ValidationError(f"Invalid repository path: {rel!r}", code="path_invalid")
        if pure.parts[0] in (".git", ".codepilot"):
            raise ValidationError(f"Path is not accessible: {rel}", code="path_forbidden")
        if self.security.is_sensitive_file(rel):
            raise ValidationError(f"Access to sensitive file '{rel}' is blocked by security policy.",
                                  code="sensitive_file")
        target = self.work.joinpath(*pure.parts)
        resolved = target.resolve()
        if not resolved.is_relative_to(self.work.resolve()):
            raise ValidationError(f"Path escapes the workspace: {rel}", code="path_invalid")
        if target.is_symlink():
            raise ValidationError(f"Symlinks are not followed: {rel}", code="path_forbidden")
        return target

    def read(self, rel: str) -> str | None:
        p = self._resolve(rel)
        if not p.is_file():
            return None
        if p.stat().st_size > self.security.max_file_size_kb * 1024:
            raise ValidationError(f"File too large to read: {rel}", code="file_too_large")
        try:
            return p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return None

    def write(self, rel: str, content: str) -> None:
        if len(content.encode()) > self.security.max_file_size_kb * 1024:
            raise ValidationError(f"File too large to write: {rel}", code="file_too_large")
        p = self._resolve(rel, for_write=True)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8", newline="")

    def delete(self, rel: str) -> bool:
        p = self._resolve(rel, for_write=True)
        if p.is_file():
            p.unlink()
            return True
        return False

    def is_file(self, rel: str) -> bool:
        try:
            return self._resolve(rel).is_file()
        except ValidationError:
            return False

    # ------------------------------------------------------------------ diff
    def _tree_files(self, root: Path) -> set[str]:
        return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not p.is_symlink()
                and ".git" not in p.relative_to(root).parts[:1] and ".codepilot" not in p.relative_to(root).parts[:1]}

    def mark_committed(self) -> None:
        if self.committed.exists():
            shutil.rmtree(self.committed)
        shutil.copytree(self.work, self.committed)

    def changes(self, baseline: str = "base") -> list[FileChange]:
        """Diff of the work tree against ``base`` (cumulative) or ``committed`` (since last push)."""
        if not self.exists():
            raise RepositoryError("Workspace not initialised.")
        base_root = self.committed if baseline == "committed" and self.committed.is_dir() else self.base
        base_files, work_files = self._tree_files(base_root), self._tree_files(self.work)
        out: list[FileChange] = []
        for rel in sorted(base_files | work_files):
            old = _read_text(base_root / rel) if rel in base_files else None
            new = _read_text(self.work / rel) if rel in work_files else None
            if rel in base_files and rel in work_files:
                if (base_root / rel).read_bytes() == (self.work / rel).read_bytes():
                    continue
                kind = "modified"
            else:
                kind = "added" if rel in work_files else "deleted"
            diff_lines = list(difflib.unified_diff(
                (old or "").splitlines(keepends=True), (new or "").splitlines(keepends=True),
                fromfile=f"a/{rel}" if old is not None else "/dev/null",
                tofile=f"b/{rel}" if new is not None else "/dev/null"))
            adds = sum(1 for line in diff_lines if line.startswith("+") and not line.startswith("+++"))
            dels = sum(1 for line in diff_lines if line.startswith("-") and not line.startswith("---"))
            out.append(FileChange(rel, kind, old, new, "".join(diff_lines), adds, dels))
        return out


def safe_extract(data: bytes, dest: Path, security: SecurityPolicy) -> int:
    """Extract a GitLab archive (single top-level folder) into ``dest``: regular files only, no path escapes,
    no .git, per-file size cap, file-count cap."""
    dest.mkdir(parents=True, exist_ok=True)
    count = 0
    max_bytes = security.max_file_size_kb * 1024 * 4
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            if not member.isfile():
                continue  # skip symlinks, hardlinks, devices, dirs (created implicitly)
            parts = PurePosixPath(member.name).parts[1:]
            if not parts or any(p in ("..", "") or p.startswith("/") for p in parts) or parts[0] == ".git":
                continue
            if member.size > max_bytes:
                continue
            count += 1
            if count > MAX_EXTRACT_FILES:
                raise ValidationError("Repository contains too many files.", code="repository_too_large")
            target = dest.joinpath(*parts)
            if not target.resolve().is_relative_to(dest.resolve()):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(member)
            if src is not None:
                target.write_bytes(src.read())
    return count


def _read_text(p: Path) -> str | None:
    try:
        return p.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None
