"""Grant or revoke the local admin role and manage server-only administrator credentials."""

import argparse
import asyncio
import re
import warnings
from getpass import GetPassWarning, getpass

from argon2 import PasswordHasher
from sqlalchemy import and_, delete, select, update
from sqlalchemy.exc import IntegrityError

from oip.config import email_address, simulated_email
from oip.db import DeviceSession, MailCode, Session, User, engine, now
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
    parser.add_argument(
        "--set-email",
        metavar="ADDRESS",
        help="Set an existing administrator's oip.test alias",
    )
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="Prompt for a new administrator password",
    )
    args = parser.parse_args()
    if args.set_email is not None:
        try:
            args.set_email = email_address(args.set_email)
        except ValueError:
            parser.error("Invalid administrator alias")
        if not simulated_email(args.set_email):
            parser.error("Only oip.test aliases are allowed")
    args.edit = bool(args.set_email or args.reset_password)
    if args.edit and (args.create or args.revoke):
        parser.error("Change administrator credentials separately from roles")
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


def prompt(parser):
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        try:
            password = getpass("New administrator password: ")
        except (EOFError, GetPassWarning):
            parser.error("A private terminal is required")
    if not 8 <= len(password) <= 128:
        parser.error("Invalid password length")
    return PasswordHasher().hash(password)


async def main():
    parser, args, target = arguments()
    try:
        hashed = None
        if args.reset_password:
            async with Session() as db:
                if not await db.scalar(select(User.is_admin).where(target)):
                    parser.error("Existing administrator required")
            hashed = prompt(parser)
        if args.create:
            # Never hold the user row or a SQLite write lock during a prompt.
            async with Session() as db:
                exists = await db.scalar(select(User.id).where(target))
            if not exists:
                if not re.fullmatch(r"[A-Za-z0-9_]{2,32}", args.username):
                    parser.error("Invalid username")
                hashed = prompt(parser)
        async with Session.begin() as db:
            await db.execute(update(User).where(target).values(username=User.username))
            user = await db.scalar(select(User).where(target).with_for_update())
            if args.create and hashed is not None:
                if user:
                    parser.error("Account already exists")
                user = User(username=args.username.lower(), password_hash=hashed)
                await add_member(db, user)
            if not user:
                parser.error("Account not found")
            if args.edit and not user.is_admin:
                parser.error("Existing administrator required")
            if args.set_email:
                if await db.scalar(
                    select(User.id).where(
                        User.email == args.set_email, User.id != user.id
                    )
                ):
                    parser.error("Alias unavailable")
                user.email, user.email_verified = args.set_email, now()
                user.mail_subscription = user.mail_language = None
            if args.revoke and simulated_email(user.email):
                user.email = user.email_verified = None
                user.mail_subscription = user.mail_language = None
            if args.reset_password:
                user.password_hash = hashed
            if user.id and (args.edit or user.is_admin != (not args.revoke)):
                await db.execute(
                    update(MailCode)
                    .where(MailCode.user_id == user.id)
                    .values(expires=now())
                )
                await db.execute(
                    delete(DeviceSession).where(DeviceSession.user_id == user.id)
                )
            user.is_admin = not args.revoke
    except IntegrityError:
        parser.error("Account or alias unavailable")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
