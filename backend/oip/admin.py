"""Grant or revoke the local admin role without changing credentials."""

import argparse
import asyncio

from sqlalchemy import select

from oip.db import Session, User, engine


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("username")
    parser.add_argument("--revoke", action="store_true")
    args = parser.parse_args()
    try:
        async with Session.begin() as db:
            user = await db.scalar(
                select(User).where(User.username == args.username.lower())
            )
            if not user:
                parser.error("Account not found")
            user.is_admin = not args.revoke
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
