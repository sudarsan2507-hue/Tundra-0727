"""Admin CLI.

    python -m app.cli create-user <username> --role admin
    python -m app.cli gen-keys
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import secrets
import sys

from cryptography.fernet import Fernet
from sqlalchemy import select

from .authentication.passwords import hash_password
from .authentication.rbac import ROLES
from .config import get_settings
from .database import session as dbs
from .database.models import User


async def create_user(username: str, role: str, password: str) -> None:
    dbs.init_engine(get_settings().database_url)
    await dbs.create_all()
    async with dbs.session_factory()() as db:
        existing = (await db.execute(select(User).where(User.username == username))).scalars().first()
        if existing:
            existing.password_hash, existing.role, existing.active = hash_password(password), role, True
            print(f"updated user {username} ({role})")
        else:
            db.add(User(username=username, password_hash=hash_password(password), role=role))
            print(f"created user {username} ({role})")
        await db.commit()
    await dbs.dispose()


def main() -> None:
    p = argparse.ArgumentParser(prog="hostlink")
    sub = p.add_subparsers(dest="cmd", required=True)
    cu = sub.add_parser("create-user")
    cu.add_argument("username")
    cu.add_argument("--role", choices=ROLES, default="admin")
    cu.add_argument("--password", help="omit to be prompted")
    sub.add_parser("gen-keys")
    a = p.parse_args()
    if a.cmd == "gen-keys":
        print(f"HOSTLINK_JWT_SECRET={secrets.token_urlsafe(48)}")
        print(f"HOSTLINK_DATA_KEY={Fernet.generate_key().decode()}")
        print(f"HOSTLINK_TURN_SECRET={secrets.token_urlsafe(32)}")
        return
    pw = a.password or getpass.getpass("password: ")
    if len(pw) < 10:
        sys.exit("password must be at least 10 characters")
    asyncio.run(create_user(a.username, a.role, pw))


if __name__ == "__main__":
    main()
