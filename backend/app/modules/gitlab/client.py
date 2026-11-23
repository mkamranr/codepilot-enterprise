"""Async GitLab REST v4 client. Always constructed with the *acting user's* OAuth token.

Only idempotent GET requests are retried. Write operations are never blindly retried — callers
check-before-create (spec §19).
"""

import asyncio
import logging
import random
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    GitLabIntegrationError,
    NotFoundError,
    ValidationError,
)

log = logging.getLogger(__name__)
RETRY_STATUSES = {429, 502, 503, 504}


def enc(value: str | int) -> str:
    return quote(str(value), safe="")


@dataclass
class PageInfo:
    page: int
    per_page: int
    total: int | None
    next_page: int | None


class GitLabClient:
    def __init__(self, http: httpx.AsyncClient, access_token: str, *, max_retries: int = 3) -> None:
        self._http = http
        self._token = access_token
        self._max_retries = max_retries

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "GitLabClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------------ core
    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token}"}
        attempts = self._max_retries if method == "GET" else 1
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                resp = await self._http.request(method, path, headers=headers, **kwargs)
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                if attempt < attempts:
                    await asyncio.sleep(min(8, 0.5 * 2 ** (attempt - 1)) + random.random() * 0.2)  # noqa: S311
                    continue
                raise GitLabIntegrationError(
                    f"GitLab is unreachable: {type(exc).__name__}", retryable=True
                ) from exc
            if resp.status_code in RETRY_STATUSES and attempt < attempts:
                await asyncio.sleep(min(8, 0.5 * 2 ** (attempt - 1)))
                continue
            self._raise_for_status(resp, method, path)
            return resp
        raise GitLabIntegrationError("GitLab request failed", retryable=True) from last_exc

    @staticmethod
    def _raise_for_status(resp: httpx.Response, method: str, path: str) -> None:
        if resp.status_code < 400:
            return
        try:
            body = resp.json()
            detail = body.get("message") or body.get("error") or body
        except Exception:
            detail = resp.text[:300]
        details = {"status": resp.status_code, "method": method, "path": path, "gitlab_message": detail}
        if resp.status_code == 401:
            raise AuthenticationError(
                "Your GitLab authorization is no longer valid. Please sign in again.",
                code="gitlab_token_invalid",
                details=details,
            )
        if resp.status_code == 403:
            raise AuthorizationError("GitLab denied this operation for your account.", code="gitlab_forbidden",
                                     details=details)
        if resp.status_code == 404:
            raise NotFoundError("The GitLab resource was not found or is not accessible to you.",
                                code="gitlab_not_found", details=details)
        if resp.status_code == 409:
            raise ConflictError("GitLab reported a conflict.", code="gitlab_conflict", details=details)
        if resp.status_code in (400, 422):
            raise ValidationError(f"GitLab rejected the request: {detail}", code="gitlab_invalid", details=details)
        raise GitLabIntegrationError(
            f"GitLab returned HTTP {resp.status_code}", details=details, retryable=resp.status_code >= 500
        )

    async def get(self, path: str, **params: Any) -> Any:
        return (await self._request("GET", path, params={k: v for k, v in params.items() if v is not None})).json()

    async def get_page(self, path: str, page: int = 1, per_page: int = 20, **params: Any) -> tuple[list, PageInfo]:
        q = {k: v for k, v in params.items() if v is not None}
        q.update(page=page, per_page=per_page)
        resp = await self._request("GET", path, params=q)
        total = resp.headers.get("x-total")
        nxt = resp.headers.get("x-next-page")
        return resp.json(), PageInfo(
            page=page,
            per_page=per_page,
            total=int(total) if total and total.isdigit() else None,
            next_page=int(nxt) if nxt and nxt.isdigit() else None,
        )

    # ------------------------------------------------------------------ users
    async def current_user(self) -> dict:
        return await self.get("/user")

    # ------------------------------------------------------------------ projects
    async def list_projects(self, *, search: str | None = None, page: int = 1, per_page: int = 20,
                            order_by: str = "last_activity_at", sort: str = "desc", starred: bool | None = None,
                            min_access_level: int | None = None) -> tuple[list, PageInfo]:
        return await self.get_page(
            "/projects", page, per_page, membership="true", simple="false", search=search, order_by=order_by,
            sort=sort, archived="false", starred=("true" if starred else None), min_access_level=min_access_level,
        )

    async def get_project(self, project_id: int | str) -> dict:
        return await self.get(f"/projects/{enc(project_id)}", license="false", statistics="false")

    # ------------------------------------------------------------------ repository
    async def list_branches(self, project_id: int, *, search: str | None = None, page: int = 1,
                            per_page: int = 50) -> tuple[list, PageInfo]:
        return await self.get_page(f"/projects/{project_id}/repository/branches", page, per_page, search=search)

    async def get_branch(self, project_id: int, branch: str) -> dict | None:
        try:
            return await self.get(f"/projects/{project_id}/repository/branches/{enc(branch)}")
        except NotFoundError:
            return None

    async def create_branch(self, project_id: int, branch: str, ref: str) -> dict:
        resp = await self._request("POST", f"/projects/{project_id}/repository/branches",
                                   params={"branch": branch, "ref": ref})
        return resp.json()

    async def list_protected_branches(self, project_id: int) -> list[dict]:
        try:
            return await self.get(f"/projects/{project_id}/protected_branches", per_page=100)
        except (AuthorizationError, NotFoundError):
            # Listing protected branches requires Maintainer; fall back to branch.protected flags.
            return []

    async def list_commits(self, project_id: int, *, ref: str | None = None, page: int = 1,
                           per_page: int = 20) -> tuple[list, PageInfo]:
        return await self.get_page(f"/projects/{project_id}/repository/commits", page, per_page, ref_name=ref)

    async def get_tree(self, project_id: int, *, path: str = "", ref: str | None = None, recursive: bool = False,
                       page: int = 1, per_page: int = 100) -> tuple[list, PageInfo]:
        return await self.get_page(f"/projects/{project_id}/repository/tree", page, per_page, path=path or None,
                                   ref=ref, recursive=str(recursive).lower())

    async def get_file(self, project_id: int, file_path: str, ref: str) -> dict:
        return await self.get(f"/projects/{project_id}/repository/files/{enc(file_path)}", ref=ref)

    async def download_archive(self, project_id: int, sha: str, max_bytes: int) -> bytes:
        headers = {"Authorization": f"Bearer {self._token}"}
        async with self._http.stream("GET", f"/projects/{project_id}/repository/archive.tar.gz",
                                     params={"sha": sha}, headers=headers) as resp:
            if resp.status_code >= 400:
                await resp.aread()
                self._raise_for_status(resp, "GET", "archive")
            chunks: list[bytes] = []
            size = 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    raise ValidationError(f"Repository archive exceeds the configured limit of {max_bytes} bytes.",
                                          code="repository_too_large")
                chunks.append(chunk)
            return b"".join(chunks)

    async def create_commit(self, project_id: int, *, branch: str, message: str, actions: list[dict]) -> dict:
        resp = await self._request("POST", f"/projects/{project_id}/repository/commits",
                                   json={"branch": branch, "commit_message": message, "actions": actions})
        return resp.json()

    # ------------------------------------------------------------------ issues
    async def list_issues(self, project_id: int, *, state: str | None = "opened", search: str | None = None,
                          labels: str | None = None, page: int = 1, per_page: int = 20) -> tuple[list, PageInfo]:
        return await self.get_page(f"/projects/{project_id}/issues", page, per_page, state=state, search=search,
                                   labels=labels, order_by="updated_at", sort="desc")

    async def get_issue(self, project_id: int, iid: int) -> dict:
        return await self.get(f"/projects/{project_id}/issues/{iid}")

    async def list_issue_notes(self, project_id: int, iid: int, per_page: int = 100) -> list[dict]:
        notes, _ = await self.get_page(f"/projects/{project_id}/issues/{iid}/notes", 1, per_page, sort="asc",
                                       order_by="created_at")
        return notes

    async def related_merge_requests(self, project_id: int, iid: int) -> list[dict]:
        try:
            return await self.get(f"/projects/{project_id}/issues/{iid}/related_merge_requests")
        except (NotFoundError, AuthorizationError):
            return []

    async def create_issue_note(self, project_id: int, iid: int, body: str) -> dict:
        resp = await self._request("POST", f"/projects/{project_id}/issues/{iid}/notes", json={"body": body})
        return resp.json()

    # ------------------------------------------------------------------ merge requests
    async def list_merge_requests(self, project_id: int, *, state: str | None = None,
                                  source_branch: str | None = None, labels: str | None = None,
                                  page: int = 1, per_page: int = 20) -> tuple[list, PageInfo]:
        return await self.get_page(f"/projects/{project_id}/merge_requests", page, per_page, state=state,
                                   source_branch=source_branch, labels=labels)

    async def create_merge_request(self, project_id: int, *, source_branch: str, target_branch: str, title: str,
                                   description: str, labels: list[str], remove_source_branch: bool = False) -> dict:
        resp = await self._request("POST", f"/projects/{project_id}/merge_requests", json={
            "source_branch": source_branch, "target_branch": target_branch, "title": title,
            "description": description, "labels": ",".join(labels), "remove_source_branch": remove_source_branch,
        })
        return resp.json()

    async def update_merge_request(self, project_id: int, iid: int, **fields: Any) -> dict:
        resp = await self._request("PUT", f"/projects/{project_id}/merge_requests/{iid}", json=fields)
        return resp.json()


def access_level_of(project: dict) -> int:
    """Effective access level from a GitLab project payload (max of project and group access)."""
    perms = project.get("permissions") or {}
    levels = [
        (perms.get("project_access") or {}).get("access_level") or 0,
        (perms.get("group_access") or {}).get("access_level") or 0,
    ]
    return max(levels)
