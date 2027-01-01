"""Grant or revoke the local admin role without changing credentials."""

import argparse
import asyncio
import re
from getpass import getpass

from argon2 import PasswordHasher
from sqlalchemy import and_, delete, select, update

from oip.config import email_address
from oip.db import DeviceSession, Session, User, engine
from oip.people import add_member, parse_public_id


def arguments():
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("username", nargs="?")
    target.add_argument(
        "--email", metavar="ADDRESS", help="Existing, verified email only"
    )
    target.add_argument("--uid", metavar="UID", help="Existing public UID")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--revoke", action="store_true")
    action.add_argument("--create", action="store_true")
    args = parser.parse_args()
    if args.create and not args.username:
        parser.error("--create requires a username")
    if args.uid is not None:
        number = parse_public_id(args.uid)
        if number is None:
            parser.error("Account not found")
        target = User.public_id == number
    elif args.email is not None:
        try:
            normalized = email_address(args.email)
        except ValueError:
            parser.error("Invalid email address")
        target = and_(User.email == normalized, User.email_verified.is_not(None))
    else:
        target = User.username == args.username.lower()
    return parser, args, and_(target, ~User.id.startswith("guest-"))


async def main():
    parser, args, target = arguments()
    try:
        hashed = None
        if args.create:
            # Never hold the user row or a SQLite write lock during a prompt.
            async with Session() as db:
                exists = await db.scalar(select(User.id).where(target))
            if not exists:
                if not re.fullmatch(r"[A-Za-z0-9_]{2,32}", args.username):
                    parser.error("Invalid username")
                password = getpass("New administrator password: ")
                if not 8 <= len(password) <= 128:
                    parser.error("Invalid password length")
                hashed = PasswordHasher().hash(password)
        async with Session.begin() as db:
            await db.execute(update(User).where(target).values(username=User.username))
            user = await db.scalar(select(User).where(target).with_for_update())
            if hashed is not None:
                if user:
                    parser.error("Account already exists")
                user = User(username=args.username.lower(), password_hash=hashed)
                await add_member(db, user)
            if not user:
                parser.error("Account not found")
            if user.id and user.is_admin != (not args.revoke):
                await db.execute(
                    delete(DeviceSession).where(DeviceSession.user_id == user.id)
                )
            user.is_admin = not args.revoke
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
