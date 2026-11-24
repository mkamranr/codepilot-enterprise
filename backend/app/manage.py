"""Operator commands.

    python -m app.manage reset-admin-password [--username admin]
    python -m app.manage rotate-secrets

Prompts for a new password (or reads ADMIN_NEW_PASSWORD) and creates or resets the local administrator account.
Use it to recover access, e.g. in Docker:  docker compose exec backend python -m app.manage reset-admin-password
(it also clears a sign-in lockout).

rotate-secrets re-encrypts every stored secret with the current ENCRYPTION_KEY; run it after moving the old key to
ENCRYPTION_KEYS_PREVIOUS and restarting.
"""

import argparse
import asyncio
import getpass
import os
import sys

from sqlalchemy import select

from app.config import get_settings
from app.core.encryption import get_cipher
from app.core.passwords import password_problem
from app.database.models import Organization
from app.database.session import dispose_engine, get_session_factory
from app.modules.administration.seeding import ensure_bootstrap
from app.modules.authentication.local_accounts import ensure_local_admin
from app.modules.authentication.session_service import SessionService


async def reset_admin_password(username: str, password: str) -> None:
    async with get_session_factory()() as db:
        await ensure_bootstrap(db)
        org = (await db.execute(select(Organization).where(Organization.slug == "default"))).scalar_one()
        user = await ensure_local_admin(db, org.id, username, password, reset_password=True)
        assert user is not None
        user.locked_until, user.failed_login_count = None, 0
        await SessionService(db).revoke_all_for_user(user.id)
        await db.commit()
    await dispose_engine()


async def rotate_secrets_command() -> dict[str, int]:
    from app.modules.audit.service import record_audit
    from app.modules.security.key_rotation import rotate_secrets

    async with get_session_factory()() as db:
        report = await rotate_secrets(db)
        org_id = (await db.execute(select(Organization.id).where(Organization.slug == "default"))).scalar()
        await record_audit(db, action="security.secrets_rotated", org_id=org_id, resource_type="system",
                           metadata={"columns": report, "total": sum(report.values())})
        await db.commit()
    await dispose_engine()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.manage")
    sub = parser.add_subparsers(dest="command", required=True)
    reset = sub.add_parser("reset-admin-password", help="create or reset the local administrator account")
    reset.add_argument("--username", default=get_settings().admin_username)
    sub.add_parser("rotate-secrets", help="re-encrypt stored secrets with the current ENCRYPTION_KEY")
    args = parser.parse_args(argv)

    if args.command == "reset-admin-password":
        password = os.environ.get("ADMIN_NEW_PASSWORD") or getpass.getpass("New password: ")
        if not os.environ.get("ADMIN_NEW_PASSWORD") and getpass.getpass("Repeat password: ") != password:
            print("Passwords do not match.", file=sys.stderr)
            return 1
        problem = password_problem(password, args.username)
        if problem:
            print(problem, file=sys.stderr)
            return 1
        asyncio.run(reset_admin_password(args.username, password))
        print(f"Local administrator '{args.username}' is ready. Other sessions of this account were signed out.")
    elif args.command == "rotate-secrets":
        report = asyncio.run(rotate_secrets_command())
        for column, n in report.items():
            print(f"  {column}: {n} re-encrypted")
        print(f"Done: {sum(report.values())} secret(s) now use key {get_cipher().primary_key_id}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
