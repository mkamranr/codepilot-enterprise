"""Re-encrypt stored secrets with the current primary ENCRYPTION_KEY (spec §13.10 secret rotation).

Rotation procedure: move the old key to ENCRYPTION_KEYS_PREVIOUS, set the new ENCRYPTION_KEY, restart, then run
``python -m app.manage rotate-secrets``. Afterwards the old key can be removed from ENCRYPTION_KEYS_PREVIOUS.
Every column whose name contains "encrypted" is covered, so new secret columns are included automatically.
"""

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.encryption import get_cipher
from app.database.base import Base


def encrypted_columns():
    for table in Base.metadata.sorted_tables:
        for col in table.columns:
            if "encrypted" in col.name:
                yield table, col


async def rotate_secrets(db: AsyncSession) -> dict[str, int]:
    cipher = get_cipher()
    prefix = f"v1:{cipher.primary_key_id}:"
    report: dict[str, int] = {}
    for table, col in encrypted_columns():
        pk = list(table.primary_key.columns)[0]
        rows = (await db.execute(select(pk, col).where(col.is_not(None), col != "", ~col.startswith(prefix)))).all()
        for row_id, value in rows:
            fresh = cipher.encrypt(cipher.decrypt(value))
            await db.execute(update(table).where(pk == row_id).values({col.name: fresh}))
        if rows:
            report[f"{table.name}.{col.name}"] = len(rows)
    return report


async def stale_secret_count(db: AsyncSession) -> int:
    from sqlalchemy import func

    prefix = f"v1:{get_cipher().primary_key_id}:"
    total = 0
    for table, col in encrypted_columns():
        total += (await db.execute(select(func.count()).select_from(table).where(
            col.is_not(None), col != "", ~col.startswith(prefix)))).scalar_one()
    return total
