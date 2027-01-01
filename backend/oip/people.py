"""Internal identifiers and public names are separate from sign-in addresses."""

import hashlib
import re
import secrets
import unicodedata

from oip.config import mail_enabled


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


def public_identity(username, name, email, *, admin=False):
    """Protect legacy handles too, including names set before linking an email."""
    if name and (discloses_address(name, email) or (not admin and reserved(name))):
        name = None
    if (
        automatic(username)
        or discloses_address(username, email)
        or (not admin and reserved(username))
    ):
        handle = "用户" + hashlib.sha256(username.encode()).hexdigest()[:6].upper()
        return {"username": handle, "name": name or handle}
    return {"username": username, "name": name}
