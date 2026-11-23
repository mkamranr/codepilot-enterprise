"""GitLab browsing endpoints. All data is fetched live with the requesting user's own token."""

import base64
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas.common import OkResponse, Page
from app.core.permissions import P
from app.database.models import EngineeringTask, GitLabInstance, Project, UserProjectPreference
from app.database.session import get_db_session, get_session_factory
from app.dependencies import CurrentUser, require_permission
from app.modules.engineering_tasks.insights import project_status, project_task_stats
from app.modules.engineering_tasks.service import TaskService
from app.modules.gitlab.client import access_level_of
from app.modules.gitlab.service import GitLabService

router = APIRouter(prefix="/gitlab", tags=["gitlab"])
MAX_FILE_BYTES = 1_000_000
ACCESS_NAMES = {10: "Guest", 15: "Read", 20: "Reporter", 30: "Developer", 40: "Maintainer", 50: "Owner"}


def svc(db: AsyncSession) -> GitLabService:
    return GitLabService(db, get_session_factory())


def project_view(p: dict, local: Project | None = None, pref: UserProjectPreference | None = None,
                 stats: dict | None = None) -> dict:
    level = access_level_of(p)
    return {
        "gitlab_project_id": p["id"],
        "id": str(local.id) if local else None,
        "name": p["name"],
        "path_with_namespace": p["path_with_namespace"],
        "namespace": (p.get("namespace") or {}).get("full_path"),
        "description": p.get("description"),
        "visibility": p.get("visibility"),
        "default_branch": p.get("default_branch"),
        "last_activity_at": p.get("last_activity_at"),
        "web_url": p.get("web_url"),
        "http_url_to_repo": p.get("http_url_to_repo"),
        "avatar_url": p.get("avatar_url"),
        "access_level": level,
        "access_level_name": ACCESS_NAMES.get(level, "None" if level == 0 else str(level)),
        "indexed_at": local.indexed_at.isoformat() if local and local.indexed_at else None,
        "favorite": bool(pref and pref.favorite),
        "pinned": bool(pref and pref.pinned),
        "tasks": stats,
        "status": project_status(stats),
    }


class InstanceView(BaseModel):
    id: uuid.UUID
    name: str
    base_url: str
    is_primary: bool


@router.get("/instances", response_model=list[InstanceView])
async def instances(current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                    db: AsyncSession = Depends(get_db_session)):
    rows = (await db.execute(select(GitLabInstance).where(
        GitLabInstance.organization_id == current.org_id, GitLabInstance.enabled.is_(True)))).scalars()
    return [InstanceView(id=i.id, name=i.name, base_url=i.base_url, is_primary=i.is_primary) for i in rows]


async def _prefs(db: AsyncSession, user_id: uuid.UUID, instance_id: uuid.UUID, gitlab_ids: list[int]):
    rows = (await db.execute(
        select(Project, UserProjectPreference)
        .outerjoin(UserProjectPreference, (UserProjectPreference.project_id == Project.id)
                   & (UserProjectPreference.user_id == user_id))
        .where(Project.instance_id == instance_id, Project.gitlab_project_id.in_(gitlab_ids)))).all()
    return {p.gitlab_project_id: (p, pref) for p, pref in rows}


@router.get("/projects")
async def list_projects(
    search: str | None = Query(None, max_length=200),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    order_by: str = Query("last_activity_at", pattern="^(last_activity_at|name|created_at|path)$"),
    sort: str = Query("desc", pattern="^(asc|desc)$"),
    min_access_level: int | None = Query(None, ge=10, le=50),
    current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
    db: AsyncSession = Depends(get_db_session),
):
    s = svc(db)
    inst = await s.primary_instance(current.org_id)
    async with s.client_for(current.user, inst) as gl:
        items, info = await gl.list_projects(search=search, page=page, per_page=per_page, order_by=order_by,
                                             sort=sort, min_access_level=min_access_level)
    prefs = await _prefs(db, current.id, inst.id, [p["id"] for p in items])
    stats = await project_task_stats(db, current, [local.id for local, _ in prefs.values()])
    return Page(items=[project_view(p, *prefs.get(p["id"], (None, None)),
                                    stats=stats.get(prefs[p["id"]][0].id) if p["id"] in prefs else None)
                       for p in items], total=info.total,
                page=page, per_page=per_page, next_page=info.next_page)


@router.get("/projects/recent")
async def recent_projects(current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                          db: AsyncSession = Depends(get_db_session)):
    rows = (await db.execute(
        select(Project, UserProjectPreference)
        .join(UserProjectPreference, UserProjectPreference.project_id == Project.id)
        .where(UserProjectPreference.user_id == current.id, Project.organization_id == current.org_id)
        .order_by(UserProjectPreference.pinned.desc(), UserProjectPreference.last_visited_at.desc().nulls_last())
        .limit(20))).all()
    return [{"id": str(p.id), "gitlab_project_id": p.gitlab_project_id, "name": p.name,
             "path_with_namespace": p.path_with_namespace, "favorite": pref.favorite, "pinned": pref.pinned,
             "last_visited_at": pref.last_visited_at.isoformat() if pref.last_visited_at else None}
            for p, pref in rows]


@router.get("/projects/workspace")
async def workspace_projects(current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                             db: AsyncSession = Depends(get_db_session)):
    """Projects the user added to their workspace (pinned) or that have tasks they can see, with task stats.

    Served from CodePilot's database (no GitLab round trip); access was verified when each project was added or
    a task was created, and task visibility is re-checked through the visible-tasks query.
    """
    visible_projects = TaskService(db).visible_tasks_query(current).with_only_columns(EngineeringTask.project_id)
    pinned = select(UserProjectPreference.project_id).where(UserProjectPreference.user_id == current.id,
                                                            UserProjectPreference.pinned.is_(True))
    rows = (await db.execute(
        select(Project, UserProjectPreference)
        .outerjoin(UserProjectPreference, (UserProjectPreference.project_id == Project.id)
                   & (UserProjectPreference.user_id == current.id))
        .where(Project.organization_id == current.org_id,
               Project.id.in_(visible_projects) | Project.id.in_(pinned)))).all()
    stats = await project_task_stats(db, current, [p.id for p, _ in rows])
    items = []
    for p, pref in rows:
        st = stats.get(p.id)
        items.append({
            "id": str(p.id), "gitlab_project_id": p.gitlab_project_id, "name": p.name,
            "path_with_namespace": p.path_with_namespace, "description": p.description,
            "default_branch": p.default_branch, "web_url": p.web_url, "avatar_url": p.avatar_url,
            "favorite": bool(pref and pref.favorite), "pinned": bool(pref and pref.pinned),
            "tasks": st, "status": project_status(st),
            "last_activity_at": (st or {}).get("last_task_at") or (
                pref.last_visited_at.isoformat() if pref and pref.last_visited_at else None),
        })
    items.sort(key=lambda i: i["last_activity_at"] or "", reverse=True)
    counts = {"all": len(items)}
    for status in ("active", "needs_approval", "idle", "not_started"):
        counts[status] = sum(1 for i in items if i["status"] == status)
    return {"items": items, "counts": counts}


async def _pref_row(db: AsyncSession, user_id: uuid.UUID, project_id: uuid.UUID) -> UserProjectPreference:
    pref = (await db.execute(select(UserProjectPreference).where(
        UserProjectPreference.user_id == user_id, UserProjectPreference.project_id == project_id))).scalar_one_or_none()
    if pref is None:
        pref = UserProjectPreference(user_id=user_id, project_id=project_id)
        db.add(pref)
    return pref


@router.get("/projects/{gitlab_project_id}")
async def get_project(gitlab_project_id: int, current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                      db: AsyncSession = Depends(get_db_session)):
    project, data, _ = await svc(db).fetch_project(current.user, gitlab_project_id)
    pref = await _pref_row(db, current.id, project.id)
    pref.last_visited_at = datetime.now(UTC)
    await db.flush()
    stats = await project_task_stats(db, current, [project.id])
    return project_view(data, project, pref, stats.get(project.id))


class FavoriteBody(BaseModel):
    favorite: bool | None = None
    pinned: bool | None = None


@router.post("/projects/{gitlab_project_id}/preferences", response_model=OkResponse)
async def set_project_preferences(gitlab_project_id: int, body: FavoriteBody,
                                  current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                                  db: AsyncSession = Depends(get_db_session)):
    project, _, _ = await svc(db).fetch_project(current.user, gitlab_project_id)
    pref = await _pref_row(db, current.id, project.id)
    if body.favorite is not None:
        pref.favorite = body.favorite
    if body.pinned is not None:
        pref.pinned = body.pinned
    return OkResponse()


@router.get("/projects/{gitlab_project_id}/branches")
async def branches(gitlab_project_id: int, search: str | None = None, page: int = Query(1, ge=1),
                   per_page: int = Query(50, ge=1, le=100),
                   current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                   db: AsyncSession = Depends(get_db_session)):
    s = svc(db)
    inst = await s.primary_instance(current.org_id)
    async with s.client_for(current.user, inst) as gl:
        items, info = await gl.list_branches(gitlab_project_id, search=search, page=page, per_page=per_page)
    return Page(items=[{
        "name": b["name"], "default": b.get("default", False), "protected": b.get("protected", False),
        "merged": b.get("merged", False), "web_url": b.get("web_url"),
        "commit": {k: (b.get("commit") or {}).get(k) for k in ("id", "short_id", "title", "author_name",
                                                                "committed_date")},
    } for b in items], total=info.total, page=page, per_page=per_page, next_page=info.next_page)


@router.get("/projects/{gitlab_project_id}/commits")
async def commits(gitlab_project_id: int, ref: str | None = None, page: int = Query(1, ge=1),
                  per_page: int = Query(20, ge=1, le=100),
                  current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                  db: AsyncSession = Depends(get_db_session)):
    s = svc(db)
    inst = await s.primary_instance(current.org_id)
    async with s.client_for(current.user, inst) as gl:
        items, info = await gl.list_commits(gitlab_project_id, ref=ref, page=page, per_page=per_page)
    keys = ("id", "short_id", "title", "author_name", "authored_date", "committed_date", "web_url")
    return Page(items=[{k: c.get(k) for k in keys} for c in items], total=info.total, page=page,
                per_page=per_page, next_page=info.next_page)


@router.get("/projects/{gitlab_project_id}/repository/tree")
async def tree(gitlab_project_id: int, path: str = "", ref: str | None = None, page: int = Query(1, ge=1),
               current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
               db: AsyncSession = Depends(get_db_session)):
    s = svc(db)
    inst = await s.primary_instance(current.org_id)
    async with s.client_for(current.user, inst) as gl:
        items, info = await gl.get_tree(gitlab_project_id, path=path, ref=ref, page=page, per_page=100)
    items.sort(key=lambda e: (e.get("type") != "tree", e.get("name", "").lower()))
    return Page(items=[{"name": e["name"], "path": e["path"], "type": e["type"]} for e in items],
                total=info.total, page=page, per_page=100, next_page=info.next_page)


@router.get("/projects/{gitlab_project_id}/repository/files")
async def file_content(gitlab_project_id: int, path: str = Query(..., min_length=1), ref: str = Query(...),
                       current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                       db: AsyncSession = Depends(get_db_session)):
    s = svc(db)
    inst = await s.primary_instance(current.org_id)
    async with s.client_for(current.user, inst) as gl:
        data = await gl.get_file(gitlab_project_id, path, ref)
    size = int(data.get("size") or 0)
    content, binary = None, False
    if size <= MAX_FILE_BYTES and data.get("encoding") == "base64":
        raw = base64.b64decode(data.get("content") or "")
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            binary = True
    return {"path": data.get("file_path", path), "ref": ref, "size": size, "content": content, "binary": binary,
            "too_large": size > MAX_FILE_BYTES, "last_commit_id": data.get("last_commit_id"),
            "blob_id": data.get("blob_id")}


def issue_view(i: dict) -> dict:
    return {
        "iid": i["iid"], "id": i["id"], "title": i["title"], "description": i.get("description"),
        "state": i.get("state"), "labels": i.get("labels", []),
        "author": (i.get("author") or {}).get("username"),
        "assignees": [a.get("username") for a in i.get("assignees") or []],
        "milestone": (i.get("milestone") or {}).get("title"),
        "created_at": i.get("created_at"), "updated_at": i.get("updated_at"), "web_url": i.get("web_url"),
        "user_notes_count": i.get("user_notes_count", 0),
    }


@router.get("/projects/{gitlab_project_id}/issues")
async def issues(gitlab_project_id: int, state: str | None = Query("opened", pattern="^(opened|closed|all)$"),
                 search: str | None = Query(None, max_length=200), labels: str | None = None,
                 page: int = Query(1, ge=1), per_page: int = Query(20, ge=1, le=100),
                 current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                 db: AsyncSession = Depends(get_db_session)):
    s = svc(db)
    inst = await s.primary_instance(current.org_id)
    async with s.client_for(current.user, inst) as gl:
        items, info = await gl.list_issues(gitlab_project_id, state=None if state == "all" else state,
                                           search=search, labels=labels, page=page, per_page=per_page)
    return Page(items=[issue_view(i) for i in items], total=info.total, page=page, per_page=per_page,
                next_page=info.next_page)


@router.get("/projects/{gitlab_project_id}/issues/{iid}")
async def issue_detail(gitlab_project_id: int, iid: int,
                       current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                       db: AsyncSession = Depends(get_db_session)):
    s = svc(db)
    inst = await s.primary_instance(current.org_id)
    async with s.client_for(current.user, inst) as gl:
        issue = await gl.get_issue(gitlab_project_id, iid)
        notes = await gl.list_issue_notes(gitlab_project_id, iid)
        mrs = await gl.related_merge_requests(gitlab_project_id, iid)
    view = issue_view(issue)
    view["comments"] = [{"id": n["id"], "author": (n.get("author") or {}).get("username"), "body": n.get("body"),
                         "created_at": n.get("created_at")} for n in notes if not n.get("system")]
    view["related_merge_requests"] = [{"iid": m["iid"], "title": m["title"], "state": m.get("state"),
                                       "web_url": m.get("web_url")} for m in mrs]
    return view


@router.get("/projects/{gitlab_project_id}/merge-requests")
async def merge_requests(gitlab_project_id: int, state: str | None = Query(None), labels: str | None = None,
                         page: int = Query(1, ge=1), per_page: int = Query(20, ge=1, le=100),
                         current: CurrentUser = Depends(require_permission(P.PROJECTS_VIEW)),
                         db: AsyncSession = Depends(get_db_session)):
    s = svc(db)
    inst = await s.primary_instance(current.org_id)
    async with s.client_for(current.user, inst) as gl:
        items, info = await gl.list_merge_requests(gitlab_project_id, state=state, labels=labels, page=page,
                                                   per_page=per_page)
    return Page(items=[{
        "iid": m["iid"], "title": m["title"], "state": m.get("state"), "source_branch": m.get("source_branch"),
        "target_branch": m.get("target_branch"), "author": (m.get("author") or {}).get("username"),
        "labels": m.get("labels", []), "web_url": m.get("web_url"), "created_at": m.get("created_at"),
        "updated_at": m.get("updated_at"), "merge_status": m.get("detailed_merge_status") or m.get("merge_status"),
    } for m in items], total=info.total, page=page, per_page=per_page, next_page=info.next_page)
