"""Grant or revoke the local admin role without changing credentials."""

import argparse
import asyncio

from sqlalchemy import select

from oip.db import Session, User, engine


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("username")
    parser.add_argument("--revoke", action="store_true")
    parser.add_argument("--create", action="store_true")
    args = parser.parse_args()
    try:
        async with Session.begin() as db:
            user = await db.scalar(
                select(User).where(User.username == args.username.lower())
            )
            if not user and args.create and not args.revoke:
                import re
                from getpass import getpass

                from argon2 import PasswordHasher

                password = getpass("New administrator password: ")
                if (
                    not re.fullmatch(r"[A-Za-z0-9_]{2,32}", args.username)
                    or not 8 <= len(password) <= 128
                ):
                    parser.error("Invalid username or password length")
                user = User(
                    username=args.username.lower(),
                    password_hash=PasswordHasher().hash(password),
                )
                db.add(user)
            if not user:
                parser.error("Account not found. Use --create for a new administrator")
            user.is_admin = not args.revoke
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
