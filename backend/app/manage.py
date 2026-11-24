"""Operator commands.

    python -m app.manage reset-admin-password [--username admin]

Prompts for a new password (or reads ADMIN_NEW_PASSWORD) and creates or resets the local administrator account.
Use it to recover access, e.g. in Docker:  docker compose exec backend python -m app.manage reset-admin-password
"""

import argparse
import asyncio
import getpass
import os
import sys

from sqlalchemy import select

from app.config import get_settings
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
        await SessionService(db).revoke_all_for_user(user.id)
        await db.commit()
    await dispose_engine()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.manage")
    sub = parser.add_subparsers(dest="command", required=True)
    reset = sub.add_parser("reset-admin-password", help="create or reset the local administrator account")
    reset.add_argument("--username", default=get_settings().admin_username)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
