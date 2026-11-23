import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Notification


async def notify(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID, ntype: str, title: str, *,
                 body: str | None = None, link: str | None = None) -> Notification:
    n = Notification(organization_id=org_id, user_id=user_id, type=ntype, title=title[:500], body=body, link=link)
    db.add(n)
    await db.flush()
    return n
