"""Audit trail for all sensitive operations (spec §13, §14.3, §18)."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redaction import redact_value
from app.database.models import AuditLog


async def record_audit(
    db: AsyncSession,
    *,
    action: str,
    org_id: uuid.UUID | None,
    user_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: Any = None,
    metadata: dict[str, Any] | None = None,
    ip_address: str | None = None,
    outcome: str = "success",
) -> AuditLog:
    entry = AuditLog(
        organization_id=org_id,
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        metadata_=redact_value(metadata or {}),
        ip_address=ip_address,
        outcome=outcome,
    )
    db.add(entry)
    await db.flush()
    return entry
