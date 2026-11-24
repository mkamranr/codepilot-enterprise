"""Role-based access control guards (spec §14).

Rules, enforced in the backend for every role and user change:

* Nobody can grant what they do not hold: a role's permissions, or a role assigned to a user, must be a
  subset of the acting administrator's own permissions (Super Admins hold everything).
* Nobody can manage someone more privileged: an administrator cannot change or disable a user whose role
  holds permissions the administrator lacks (e.g. an Admin cannot demote a Super Admin).
* Super Admin is only granted, changed or removed by a Super Admin, and the last active Super Admin can be
  neither demoted nor disabled.
* Administrators cannot change their own role, disable themselves or edit the role they hold.
* System roles cannot be deleted or renamed; the Super Admin role always has every permission.
"""

import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError, ConflictError, ValidationError
from app.core.permissions import ALL_PERMISSIONS
from app.database.models import Role, User
from app.dependencies import CurrentUser

SUPER_ADMIN = "super_admin"
ROLE_NAME = re.compile(r"^[a-z][a-z0-9_]{1,49}$")


def is_super_admin(current: CurrentUser) -> bool:
    return current.user.role.name == SUPER_ADMIN


def ensure_grantable(current: CurrentUser, permissions: list[str] | set[str]) -> None:
    unknown = set(permissions) - set(ALL_PERMISSIONS)
    if unknown:
        raise ValidationError(f"Unknown permissions: {sorted(unknown)}", code="unknown_permission")
    if is_super_admin(current):
        return
    missing = set(permissions) - set(current.permissions)
    if missing:
        raise AuthorizationError("You cannot grant permissions you do not hold yourself: "
                                 + ", ".join(sorted(missing)), code="privilege_escalation")


async def active_super_admins(db: AsyncSession, org_id: uuid.UUID, *, excluding: uuid.UUID | None = None) -> int:
    q = select(func.count()).select_from(User).join(Role, Role.id == User.role_id).where(
        User.organization_id == org_id, User.is_active.is_(True), Role.name == SUPER_ADMIN)
    if excluding is not None:
        q = q.where(User.id != excluding)
    return (await db.execute(q)).scalar_one()


async def ensure_can_manage_user(db: AsyncSession, current: CurrentUser, target: User, *,
                                 new_role: Role | None, deactivate: bool) -> None:
    changes_role = new_role is not None and new_role.id != target.role_id
    if target.id == current.id and (deactivate or changes_role):
        raise ValidationError("You cannot change your own role or disable your own account.", code="self_change")
    if not is_super_admin(current):
        if target.role.name == SUPER_ADMIN:
            raise AuthorizationError("Only a Super Admin can change a Super Admin account.",
                                     code="privilege_escalation")
        if set(target.role.permissions or []) - set(current.permissions):
            raise AuthorizationError("This user holds permissions you do not have; ask a Super Admin.",
                                     code="privilege_escalation")
        if new_role is not None and new_role.name == SUPER_ADMIN:
            raise AuthorizationError("Only a Super Admin can grant Super Admin.", code="privilege_escalation")
        if new_role is not None:
            ensure_grantable(current, new_role.permissions or [])
    leaves_super = target.role.name == SUPER_ADMIN and target.is_active and (
        deactivate or (changes_role and new_role.name != SUPER_ADMIN))
    if leaves_super and await active_super_admins(db, target.organization_id, excluding=target.id) == 0:
        raise ConflictError("This is the last active Super Admin; promote someone else first.",
                            code="last_super_admin")


def ensure_can_edit_role(current: CurrentUser, role: Role, new_permissions: list[str] | None) -> None:
    if role.name == SUPER_ADMIN:
        raise ValidationError("The Super Admin role always has all permissions.", code="role_not_editable")
    if role.id == current.user.role_id:
        raise AuthorizationError("You cannot edit the role you hold; ask another administrator.",
                                 code="privilege_escalation")
    if not is_super_admin(current):
        if set(role.permissions or []) - set(current.permissions):
            raise AuthorizationError("This role holds permissions you do not have; ask a Super Admin.",
                                     code="privilege_escalation")
    if new_permissions is not None:
        ensure_grantable(current, new_permissions)


def validate_role_name(name: str) -> str:
    name = name.strip().lower()
    if not ROLE_NAME.match(name):
        raise ValidationError("Role key must be 2-50 characters: lowercase letters, digits and underscores, "
                              "starting with a letter.", code="invalid_role_name")
    return name
