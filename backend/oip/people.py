"""Internal identifiers and public names are separate from sign-in addresses."""

import re
import secrets
import unicodedata

from sqlalchemy import false, update
from sqlalchemy.exc import IntegrityError

from oip import db
from oip.config import mail_enabled
from oip.db import User


def parse_public_id(value):
    # String validation before SQL avoids MySQL's permissive numeric coercion.
    if isinstance(value, str) and re.fullmatch("[1-9][0-9]{7}", value):
        return int(value)
    return None


async def add_member(session, account):
    """Retry only the UID unique index. Never repeat a verification or login."""
    if session.bind.dialect.name == "sqlite":
        # In legacy sqlite3 transaction mode an outer SELECT does not start a
        # transaction. Ensure releasing this savepoint cannot commit the signup.
        await session.execute(
            update(User).where(false()).values(username=User.username)
        )
    for _ in range(32):
        account.public_id = db.new_public_id()
        try:
            async with session.begin_nested():
                session.add(account)
                await session.flush()
            return
        except IntegrityError as error:
            # Other conflicts, including duplicate mailboxes, retain their
            # existing errors and roll back the surrounding transaction.
            original = error.orig
            duplicate = (
                getattr(original, "sqlite_errorname", None)
                == "SQLITE_CONSTRAINT_UNIQUE"
                and "users.public_id" in str(original)
            ) or (original.args[0] == 1062 and "ix_users_public_id" in str(original))
            if not duplicate:
                raise
    raise RuntimeError("Could not allocate a unique public ID")


def registration_open():
    # The test-only credential fixture must never open social sign-up or the UI.
    return mail_enabled()


def new_username():
    # The separator cannot occur in legacy user-chosen names.
    return "u-" + secrets.token_hex(12)


def automatic(username):
    return username.startswith("u-")


def discloses_address(name, email):
    label = unicodedata.normalize("NFKC", name).casefold()
    if "@" in label:
        return True
    local = (email or "").partition("@")[0].casefold()
    return bool(local and (label == local or len(local) >= 3 and local in label))


class ReservedNickname(ValueError):
    pass


def reserved(value):
    # Match the visible letters across case, width, punctuation and joiners.
    # Do not treat an innocent inner substring (e.g. badminton) as a role.
    label = unicodedata.normalize("NFKD", value).casefold()
    letters = "".join(c for c in label if c.isalnum())
    return (
        any(
            tag in letters
            for tag in (
                "官方",
                "管理员",
                "管理員",
                "openinvestpilot",
                "administrator",
                "official",
            )
        )
        or any(
            re.search(r"(?<![a-z])(?:admin|oip)(?![a-z])", text)
            for text in (label, letters)
        )
        or letters.endswith("admin")
        or letters.startswith("admin")
    )


def nickname(value, email=None, *, admin=False):
    name = " ".join(value.split())
    if (
        discloses_address(name, email)
        or any(unicodedata.category(c)[0] == "C" and c != "\u200d" for c in name)
        or (name and not any(unicodedata.category(c)[0] in "LNPS" for c in name))
    ):
        raise ValueError("Invalid nickname")
    if not admin and reserved(name):
        raise ReservedNickname
    return name or None


def public_identity(public_id, name, email, *, admin=False):
    """No provider handles, login names or contact addresses on public surfaces."""
    if name and (discloses_address(name, email) or (not admin and reserved(name))):
        name = None
    suffix = str(public_id)[-4:] if public_id else ""
    return {
        "name": name or ("用户" + suffix if suffix else "访客"),
        "name_en": name or ("User " + suffix if suffix else "Guest"),
        "default_name": not bool(name),
    }


def display_identity(account):
    return public_identity(
        account.public_id, account.nickname, account.email, admin=account.is_admin
    )
