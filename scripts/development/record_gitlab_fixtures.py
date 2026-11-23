"""Record GitLab REST v4 responses from a real instance and compare them with the test fixtures.

The committed fixtures in backend/tests/fixtures/gitlab were written from the GitLab API documentation, because
the development machine cannot reach the (air-gapped) production GitLab. Run this script *inside* that network to
check that the real API returns the shapes the backend relies on, and optionally refresh the fixtures.

It performs **read-only GET requests only**, with your own token (personal access token with `read_api`, or an
OAuth access token) - it never creates branches, commits or merge requests. Output is redacted before it is
written: tokens, emails, names, avatar/web URLs and free text are replaced, so the files are safe to carry out of
the air-gapped network after review.

Usage (from backend/, so the project's httpx is available):

    uv run python ../scripts/development/record_gitlab_fixtures.py \
        --base-url https://gitlab.corp.example --project-id 1234 --issue-iid 12 \
        --file-path README.md --out ../.tmp/gitlab-recorded [--ca-bundle /etc/ssl/corp-ca.pem]

    # token comes from $GITLAB_TOKEN (never pass it on the command line)

Then compare:  (also printed automatically at the end of a recording run)

    uv run python ../scripts/development/record_gitlab_fixtures.py --compare ../.tmp/gitlab-recorded

The comparison reports, per fixture, keys that the real API returned but the fixture lacks (usually harmless) and
keys the fixture has that the real API did not return (these matter: the backend may rely on them).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

FIXTURES = Path(__file__).resolve().parents[2] / "backend" / "tests" / "fixtures" / "gitlab"

# Keys whose values are replaced (structure and type are kept).
REDACT_STRING_KEYS = {
    "email", "public_email", "commit_email", "author_email", "committer_email", "name", "username", "author_name",
    "committer_name", "title", "description", "body", "message", "note", "bio", "location", "skype", "linkedin",
    "twitter", "website_url", "organization", "job_title", "path", "path_with_namespace", "name_with_namespace",
    "full_path", "full_name", "ssh_url_to_repo", "http_url_to_repo", "web_url", "avatar_url", "readme_url",
    "content", "file_name", "file_path", "blob_id", "commit_id", "last_commit_id", "id_str", "sha", "short_id",
    "source_branch", "target_branch", "ref", "default_branch", "token", "access_token", "refresh_token",
    "private_token", "runners_token", "reference", "references", "issue_ref",
}
TOKENISH = re.compile(r"(glpat|gloas|glrt|gldt|glptt|glsoat)-[A-Za-z0-9_\-]{10,}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def redact(value: Any, key: str | None = None) -> Any:
    if isinstance(value, dict):
        return {k: redact(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, key) for v in value]
    if isinstance(value, str):
        if key in REDACT_STRING_KEYS:
            return f"<redacted:{key}>" if value else value
        value = TOKENISH.sub("<redacted:token>", value)
        return EMAIL.sub("<redacted:email>", value)
    return value


def endpoints(project_id: int, issue_iid: int | None, branch: str | None, file_path: str | None) -> dict[str, str]:
    """fixture file name -> API path (relative to /api/v4)."""
    p = f"/projects/{project_id}"
    eps = {
        "user.json": "/user",
        "projects.json": "/projects?membership=true&per_page=5&order_by=last_activity_at",
        "project_42.json": p,
        "branches.json": f"{p}/repository/branches?per_page=5",
        "protected_branches.json": f"{p}/protected_branches",
        "commits.json": f"{p}/repository/commits?per_page=5",
        "tree.json": f"{p}/repository/tree?per_page=20",
        "issues.json": f"{p}/issues?per_page=5&state=opened",
        "merge_requests.json": f"{p}/merge_requests?per_page=5",
    }
    if branch:
        eps["branch_main.json"] = f"{p}/repository/branches/{quote(branch, safe='')}"
    if issue_iid:
        eps["issue_7.json"] = f"{p}/issues/{issue_iid}"
        eps["issue_7_notes.json"] = f"{p}/issues/{issue_iid}/notes?per_page=5"
    if file_path and branch:
        eps["file_discounts.json"] = f"{p}/repository/files/{quote(file_path, safe='')}?ref={quote(branch, safe='')}"
    return eps


def record(args: argparse.Namespace) -> int:
    token = os.environ.get("GITLAB_TOKEN")
    if not token:
        print("Set GITLAB_TOKEN to a read_api personal access token or OAuth access token.", file=sys.stderr)
        return 2
    verify: bool | str = args.ca_bundle or not args.insecure
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    api = args.base_url.rstrip("/") + "/api/v4"
    failures = 0
    with httpx.Client(headers={"Authorization": f"Bearer {token}"}, verify=verify, timeout=30) as client:
        project = client.get(f"{api}/projects/{args.project_id}")
        project.raise_for_status()
        branch = args.branch or project.json().get("default_branch")
        for name, path in endpoints(args.project_id, args.issue_iid, branch, args.file_path).items():
            resp = client.get(api + path)
            status = f"{resp.status_code}"
            if resp.status_code != 200:
                failures += 1
                print(f"  {name:28} {status}  {path}")
                continue
            body = redact(resp.json())
            headers = {k: v for k, v in resp.headers.items() if k.lower() in {"x-total", "x-next-page", "x-page",
                                                                              "x-per-page", "x-total-pages"}}
            (out / name).write_text(json.dumps(body, indent=1), encoding="utf-8")
            if headers:
                (out / f"{name}.headers").write_text(json.dumps(headers, indent=1), encoding="utf-8")
            print(f"  {name:28} {status}  {path}")
    print(f"\nRecorded into {out} ({failures} failed). Review the files before moving them out of the network.\n")
    compare(out)
    return 1 if failures else 0


def shape(value: Any, prefix: str = "") -> set[str]:
    """Flattened key paths; list items are merged under `[]`."""
    keys: set[str] = set()
    if isinstance(value, dict):
        for k, v in value.items():
            keys.add(prefix + k)
            keys |= shape(v, f"{prefix}{k}.")
    elif isinstance(value, list):
        for item in value:
            keys |= shape(item, f"{prefix}[].")
    return keys


def compare(recorded_dir: Path) -> int:
    missing_total = 0
    for rec in sorted(recorded_dir.glob("*.json")):
        fixture = FIXTURES / rec.name
        if not fixture.exists():
            continue
        real = shape(json.loads(rec.read_text(encoding="utf-8")))
        ours = shape(json.loads(fixture.read_text(encoding="utf-8")))
        # Values that are null in one and an object in the other legitimately differ in nested keys; only top two
        # levels are compared strictly.
        missing = sorted(k for k in ours - real if k.count(".") <= 2)
        extra = sorted(real - ours)
        missing_total += len(missing)
        mark = "OK " if not missing else "!! "
        print(f"{mark}{rec.name}: {len(extra)} extra key(s) in real API, {len(missing)} fixture key(s) not returned")
        for k in missing:
            print(f"      fixture-only: {k}")
    if missing_total:
        print("\nFixture-only keys may be fields the backend reads that your GitLab version does not return. "
              "Check backend/app/modules/gitlab/ for their use.")
    return 1 if missing_total else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--compare", metavar="DIR", help="only compare a previously recorded directory")
    ap.add_argument("--base-url", help="GitLab base URL, e.g. https://gitlab.corp.example")
    ap.add_argument("--project-id", type=int, help="numeric id of a project you can read")
    ap.add_argument("--issue-iid", type=int, help="an issue iid in that project")
    ap.add_argument("--branch", help="branch to read (defaults to the project's default branch)")
    ap.add_argument("--file-path", help="a file in the repository, e.g. README.md")
    ap.add_argument("--out", default=".tmp/gitlab-recorded")
    ap.add_argument("--ca-bundle", help="PEM bundle for an internal CA")
    ap.add_argument("--insecure", action="store_true", help="disable TLS verification (diagnostics only)")
    args = ap.parse_args()
    if args.compare:
        return compare(Path(args.compare))
    if not args.base_url or not args.project_id:
        ap.error("--base-url and --project-id are required for recording")
    return record(args)


if __name__ == "__main__":
    raise SystemExit(main())
