"""Internal identifiers and public names are separate from sign-in addresses."""

import hashlib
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


def nickname(value, email=None):
    name = " ".join(value.split())
    if (
        discloses_address(name, email)
        or any(unicodedata.category(c)[0] == "C" and c != "\u200d" for c in name)
        or (name and not any(unicodedata.category(c)[0] in "LNPS" for c in name))
    ):
        raise ValueError("Invalid nickname")
    return name or None


def public_identity(username, name, email):
    """Protect legacy handles too, including names set before linking an email."""
    if name and discloses_address(name, email):
        name = None
    if automatic(username) or discloses_address(username, email):
        handle = "用户" + hashlib.sha256(username.encode()).hexdigest()[:6].upper()
        return {"username": handle, "name": name or handle}
    return {"username": username, "name": name}
