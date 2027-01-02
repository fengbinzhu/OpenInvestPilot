"""Operator actions are explicit. Preview startup can read only preview-ai.env."""

import fcntl
import os
import runpy
import secrets
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

BASE = Path("/pan1/web")
SERVICE = "service.env"
PREVIEW = "preview-ai.env"
VAULT = "OIP_AI_VAULT_KEY"
CHECK = runpy.run_path(str(Path(__file__).with_name("check-env.py")))
REQUIRED = CHECK["GROUPS"]["AI"]
FIELDS = REQUIRED + CHECK["GROUPS"]["AI 选项"]
ERROR = "操作未完成。请检查配置、文件所有者、600 权限和主密钥的独立性。"


def version(path):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    return st.st_dev, st.st_ino, st.st_ctime_ns, st.st_size


@contextmanager
def editing(base):
    # Serialize these two tools without creating lock files. The final
    # version check also catches concurrent changes by a different editor.
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def preview(path):
    try:
        values = CHECK["parse"](path)
    except FileNotFoundError:
        if path.is_symlink():
            raise
        return {}
    if set(values) - set(FIELDS):
        raise ValueError
    CHECK["validate_ai"](values)
    return values


def publish(dest, content, before, verify):
    temp = None
    try:
        with NamedTemporaryFile(dir=dest.parent, prefix=".ai-", delete=False) as out:
            temp = Path(out.name)
            os.fchmod(out.fileno(), 0o600)
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        verify(temp)
        if version(dest) != before:
            raise ValueError
        os.replace(temp, dest)
        folder = os.open(dest.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def generate(base):
    with editing(base):
        path = base / SERVICE
        previous = version(path)
        raw = bytearray()
        env = CHECK["parse"](path, original=raw)
        if env.get(VAULT):
            # Do not rewrite even an invalid existing secret.
            CHECK["ai_settings"]()["vault_key"](env)
            return False
        vault = secrets.token_urlsafe(32)
        ending = b"\r\n" if b"\r\n" in raw else b"\n"
        line = (VAULT + "=" + vault).encode("ascii")
        if VAULT in env:
            rows = raw.splitlines(keepends=True)
            for i, row in enumerate(rows):
                if row.strip().startswith((VAULT + "=").encode("ascii")):
                    rows[i] = line + row[len(row.rstrip(b"\r\n")) :]
                    break
            content = b"".join(rows)
        else:
            joiner = ending if raw and not raw.endswith(b"\n") else b""
            content = bytes(raw) + joiner + line + ending

        def verify(temp):
            values = CHECK["parse"](temp)
            if values != {**env, VAULT: vault}:
                raise ValueError
            CHECK["ai_settings"]()["vault_key"](values)

        publish(path, content, previous, verify)
        return True


def sync(base):
    with editing(base):
        src, dest = base / SERVICE, base / PREVIEW
        source_version, previous = version(src), version(dest)
        literals = {}
        env = CHECK["parse"](src, literals=literals)
        if not all(env.get(k) for k in REQUIRED):
            raise ValueError
        CHECK["validate_ai"](env)
        original = preview(dest)
        vault = original.get(VAULT) or secrets.token_urlsafe(32)
        # Compare decoded bytes, not encodings. A conflict is an operator
        # error. Rotating the old key would orphan existing connections.
        decode = CHECK["ai_settings"]()["vault_key"]
        if decode({**env, VAULT: vault}) == decode(env):
            raise ValueError
        names = [k for k in FIELDS if k != VAULT and env.get(k)]
        lines = [f"{k}={literals[k]}" for k in names] + [f"{VAULT}={vault}"]

        def verify(temp):
            expected = {k: env[k] for k in names}
            if (
                preview(temp) != {**expected, VAULT: vault}
                or version(src) != source_version
            ):
                raise ValueError

        publish(dest, ("\n".join(lines) + "\n").encode(), previous, verify)


def configure_preview(base):
    for name in tuple(os.environ):
        if name.startswith(("OIP_AI_", "OIP_EVOLVE_")):
            del os.environ[name]
    values = preview(base / PREVIEW)
    if values:
        CHECK["ai_settings"]()["vault_key"](
            {**values, "OIP_SECRET_KEY": os.getenv("OIP_SECRET_KEY", "")}
        )
        os.environ.update({k: v for k, v in values.items() if v})


def main(args, base=BASE):
    try:
        if args == ["generate"]:
            if generate(base):
                print("已生成独立主密钥。请与数据库分开保管。")
            else:
                print("主密钥已存在，未改动。")
            return 0
        if args == ["sync"]:
            sync(base)
            print("AI 配置已同步，重启预览后生效。")
            return 0
        if args in (["preview-api"], ["preview-worker"]):
            configure_preview(base)
            if args == ["preview-api"]:
                launch = ["-IB", str(base / "tools" / "mail_tools.py"), "preview-api"]
            else:
                launch = ["-B", "-m", "oip.worker"]
            os.execv(sys.executable, [sys.executable, *launch])
    except (OSError, ValueError, RuntimeError, KeyError, OverflowError):
        print(ERROR, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已取消。", file=sys.stderr)
        return 2
    print("参数错误。", file=sys.stderr)
    return 2


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main(sys.argv[1:]))
