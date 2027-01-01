"""Host-only SMTP helper. The preview process never opens the production file."""

import getpass
import os
import runpy
import smtplib
import ssl
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

BASE = Path("/pan1/web")
PREVIEW = "preview-mail.env"
SERVICE = "service.env"
CHECK = runpy.run_path(str(Path(__file__).with_name("check-env.py")))
MAIL = CHECK["GROUPS"]["邮件"]
TURNSTILE = CHECK["GROUPS"]["Turnstile"]
INVALID = "配置为空、不完整、格式错误或权限不正确。请检查文件所有者及 600 权限。"


def read(path, *, optional=False):
    literals = {}
    try:
        values = CHECK["parse"](path, literals=literals)
    except FileNotFoundError:
        if optional and not path.is_symlink():
            return {}, {}
        raise
    keys = MAIL if path.name == SERVICE else MAIL + TURNSTILE
    return (
        {k: values[k] for k in keys if k in values},
        {k: literals[k] for k in keys if k in literals},
    )


def require_mail(values):
    from oip.config import email_address

    fields = [values.get(k, "") for k in MAIL]
    if (
        not all(v.strip() for v in fields)
        or not CHECK["valid"]("邮件", fields, values, BASE)
        or values["OIP_MAIL_FROM"] != values["OIP_MAIL_USER"]
        or not email_address(values["OIP_MAIL_FROM"])
    ):
        raise ValueError


def sync(base):
    """Replace just the seven mail fields, retaining preview-specific Turnstile."""
    values, mail = read(base / SERVICE)
    require_mail(values)
    dest = base / PREVIEW
    _, prior = read(dest, optional=True)
    rows = [f"{key}={mail[key]}" for key in MAIL]
    rows.extend(f"{key}={prior[key]}" for key in TURNSTILE if key in prior)
    tmp = None
    try:
        with NamedTemporaryFile(dir=base, prefix=".mail-", delete=False) as out:
            tmp = Path(out.name)
            os.fchmod(out.fileno(), 0o600)
            out.write(("\n".join(rows) + "\n").encode())
            out.flush()
            os.fsync(out.fileno())
        parsed, _ = read(tmp)
        if any(parsed[k] != values[k] for k in MAIL):
            raise ValueError
        os.replace(tmp, dest)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def clear_mail():
    for key in tuple(os.environ):
        if key.startswith(("OIP_MAIL_", "OIP_TURNSTILE_")):
            del os.environ[key]


def configure_preview(base):
    clear_mail()
    values, _ = read(base / PREVIEW, optional=True)
    if any(values.get(k) for k in MAIL):
        require_mail(values)
    if bool(values.get(TURNSTILE[0])) != bool(values.get(TURNSTILE[1])):
        raise ValueError
    os.environ.update({k: v for k, v in values.items() if v})


def trial(base, name):
    # Importing oip.mail also defines the quota tables. No database is contacted.
    clear_mail()
    os.environ.pop("OIP_DB_HOST", None)
    os.environ.update(
        OIP_CHILD="1",
        OIP_ENV="development",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        OIP_PUBLIC_URL=CHECK["FIXED"]["OIP_PUBLIC_URL"],
    )
    values, _ = read(base / name)
    require_mail(values)
    os.environ.update({k: values[k] for k in MAIL})
    from oip import mail
    from oip.config import email_address

    try:
        recipient = email_address(
            getpass.getpass("测试收件邮箱（输入时不回显） ")
            if sys.stdin.isatty()
            else sys.stdin.readline().rstrip("\r\n")
        )
    except (EOFError, ValueError):
        print("收件地址不正确。", file=sys.stderr)
        return 2
    text = "这是一封 OpenInvestPilot 发信测试邮件，无需回复。"
    try:
        msg = mail.message(
            recipient, "OpenInvestPilot 邮件测试", text, f"<p>{text}</p>", "zh"
        )
        mail.smtp(msg)
    except smtplib.SMTPAuthenticationError:
        error = "认证失败，请检查账号、应用专用密码和组织策略。"
    except ssl.SSLCertVerificationError:
        error = "证书失败，请检查主机名和证书链。"
    except (
        smtplib.SMTPRecipientsRefused,
        smtplib.SMTPSenderRefused,
        smtplib.SMTPDataError,
    ):
        error = "被拒收，请检查发件权限、收件地址和配额。"
    except (smtplib.SMTPException, OSError):
        error = "连接失败，请检查主机、端口、网络和 TLS 设置。"
    else:
        print("SMTP 已接受测试邮件，请检查收件箱和垃圾邮件。")
        return 0
    print(error, file=sys.stderr)
    return 1


def main(args, base=BASE):
    try:
        if args == ["sync"]:
            sync(base)
            print("邮件配置已同步，重启预览后生效。")
            return 0
        if args == ["preview-api"]:
            configure_preview(base)
            script = str(base / "tools" / "preview.py")
            os.execv(sys.executable, [sys.executable, "-B", script, "api"])
        if args == ["test"]:
            return trial(base, SERVICE)
        if (
            len(args) == 2
            and args[0] == "test"
            and args[1] in {PREVIEW, str(base / PREVIEW)}
        ):
            return trial(base, PREVIEW)
        print(
            "用法：test-mail.sh [preview-mail.env]，收件人按提示输入。", file=sys.stderr
        )
    except (ValueError, OSError, KeyError):
        print(INVALID, file=sys.stderr)
    except KeyboardInterrupt:
        print("已取消。", file=sys.stderr)
    return 2


if __name__ == "__main__":
    os.umask(0o077)
    sys.path.insert(0, str(BASE / "OpenInvestPilot" / "backend"))
    sys.exit(main(sys.argv[1:]))
