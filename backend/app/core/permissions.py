"""Permission catalogue and default role grants (spec §14)."""

from enum import StrEnum


class P(StrEnum):
    PROJECTS_VIEW = "projects.view"
    PROJECTS_MANAGE = "projects.manage"
    TASKS_CREATE = "tasks.create"
    TASKS_VIEW = "tasks.view"
    TASKS_VIEW_ALL = "tasks.view_all"
    TASKS_CANCEL = "tasks.cancel"
    TASKS_APPROVE_PLAN = "tasks.approve_plan"
    TASKS_APPROVE_CHANGES = "tasks.approve_changes"
    TASKS_APPROVE_MR = "tasks.approve_mr"
    TASKS_EXECUTE_AUTONOMOUS = "tasks.execute_autonomous"
    REVIEWS_VIEW = "reviews.view"
    REVIEWS_MANAGE = "reviews.manage"
    SETTINGS_VIEW = "settings.view"
    SETTINGS_MANAGE = "settings.manage"
    USERS_VIEW = "users.view"
    USERS_MANAGE = "users.manage"
    AUDIT_VIEW = "audit.view"
    SYSTEM_HEALTH_VIEW = "system.health_view"


ALL_PERMISSIONS = [p.value for p in P]

# Catalogue shown in the role editor: (group, label, description, sensitive). "Sensitive" permissions grant
# administrative power or bypass a human checkpoint and are highlighted in the UI.
PERMISSION_INFO: dict[str, tuple[str, str, str, bool]] = {
    P.PROJECTS_VIEW: ("Projects", "View projects", "Browse GitLab projects the user can access.", False),
    P.PROJECTS_MANAGE: ("Projects", "Manage projects", "Change project-level settings and overrides.", True),
    P.TASKS_CREATE: ("Tasks", "Create tasks", "Create and start engineering tasks; index repositories.", False),
    P.TASKS_VIEW: ("Tasks", "View tasks", "See tasks on projects the user can read in GitLab.", False),
    P.TASKS_VIEW_ALL: ("Tasks", "View all tasks", "Reserved for organization-wide task reporting.", False),
    P.TASKS_CANCEL: ("Tasks", "Cancel tasks", "Cancel running tasks they can see.", False),
    P.TASKS_APPROVE_PLAN: ("Approvals", "Approve plans", "Approve or reject implementation plans.", False),
    P.TASKS_APPROVE_CHANGES: ("Approvals", "Approve changes",
                              "Approve code changes, sensitive commands and high-risk changes.", False),
    P.TASKS_APPROVE_MR: ("Approvals", "Approve merge requests", "Approve creating the merge request.", False),
    P.TASKS_EXECUTE_AUTONOMOUS: ("Tasks", "Autonomous execution",
                                 "Run tasks without human checkpoints where policy allows.", True),
    P.REVIEWS_VIEW: ("Reviews", "View reviews", "See AI review results.", False),
    P.REVIEWS_MANAGE: ("Reviews", "Manage reviews", "Dismiss or re-run review findings.", False),
    P.SETTINGS_VIEW: ("Administration", "View settings", "Read administration settings (no secrets).", True),
    P.SETTINGS_MANAGE: ("Administration", "Manage settings",
                        "Change GitLab, AI, execution, policy and security settings.", True),
    P.USERS_VIEW: ("Administration", "View users", "List users, roles and sessions.", True),
    P.USERS_MANAGE: ("Administration", "Manage users and roles",
                     "Change roles, disable accounts, end sessions, edit roles.", True),
    P.AUDIT_VIEW: ("Administration", "View audit log", "Read and export the audit log and security events.", True),
    P.SYSTEM_HEALTH_VIEW: ("Administration", "View system health", "See dependency and worker health.", False),
}

_DEVELOPER = [
    P.PROJECTS_VIEW,
    P.TASKS_CREATE,
    P.TASKS_VIEW,
    P.TASKS_CANCEL,
    P.TASKS_APPROVE_PLAN,
    P.TASKS_APPROVE_CHANGES,
    P.TASKS_APPROVE_MR,
    P.REVIEWS_VIEW,
]
_REVIEWER = [
    P.PROJECTS_VIEW,
    P.TASKS_VIEW,
    P.TASKS_APPROVE_PLAN,
    P.TASKS_APPROVE_CHANGES,
    P.TASKS_APPROVE_MR,
    P.REVIEWS_VIEW,
    P.REVIEWS_MANAGE,
]
_VIEWER = [P.PROJECTS_VIEW, P.TASKS_VIEW, P.REVIEWS_VIEW]
_ADMIN = sorted(set(_DEVELOPER + _REVIEWER) | {
    P.PROJECTS_MANAGE,
    P.TASKS_VIEW_ALL,
    P.TASKS_EXECUTE_AUTONOMOUS,
    P.SETTINGS_VIEW,
    P.SETTINGS_MANAGE,
    P.USERS_VIEW,
    P.USERS_MANAGE,
    P.AUDIT_VIEW,
    P.SYSTEM_HEALTH_VIEW,
})

DEFAULT_ROLES: dict[str, dict] = {
    "super_admin": {"display_name": "Super Admin", "permissions": ALL_PERMISSIONS},
    "admin": {"display_name": "Admin", "permissions": [p.value for p in _ADMIN]},
    "developer": {"display_name": "Developer", "permissions": [p.value for p in _DEVELOPER]},
    "reviewer": {"display_name": "Reviewer", "permissions": [p.value for p in _REVIEWER]},
    "viewer": {"display_name": "Viewer", "permissions": [p.value for p in _VIEWER]},
}

DEFAULT_ROLE_FOR_NEW_USERS = "developer"

# Minimal GitLab access levels (https://docs.gitlab.com/ee/api/members.html#roles)
GITLAB_GUEST = 10
GITLAB_REPORTER = 20
# Pseudo level: can read the repository (Reporter+, or non-member of a public/internal project).
GITLAB_READ = 15
GITLAB_DEVELOPER = 30
GITLAB_MAINTAINER = 40
GITLAB_OWNER = 50
