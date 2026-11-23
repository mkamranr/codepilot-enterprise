"""Configuration change tracking: every admin change is versioned (secrets masked) and audited."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redaction import redact_value
from app.database.models import ConfigVersion
from app.modules.audit.service import record_audit

SECRET_FIELDS = {"encrypted_api_key", "encrypted_client_secret", "encrypted_service_token", "api_key",
                 "client_secret", "service_token"}


def snapshot(obj: Any, fields: list[str] | None = None) -> dict:
    data: dict[str, Any] = {}
    cols = fields or [c.key for c in obj.__table__.columns]
    for c in cols:
        v = getattr(obj, c, None)
        if c in SECRET_FIELDS:
            data[c.replace("encrypted_", "") + "_set"] = bool(v)
            continue
        data[c] = v if isinstance(v, str | int | float | bool | list | dict | type(None)) else str(v)
    return redact_value(data)


async def record_config_change(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID | None,
                               resource_type: str, resource_id: uuid.UUID | None, action: str, data: dict,
                               ip: str | None = None) -> None:
    db.add(ConfigVersion(organization_id=org_id, resource_type=resource_type, resource_id=resource_id,
                         action=action, snapshot=data, changed_by=user_id))
    await record_audit(db, action=f"config.{resource_type}.{action}", org_id=org_id, user_id=user_id,
                       resource_type=resource_type, resource_id=resource_id, ip_address=ip,
                       metadata={"snapshot": data})
