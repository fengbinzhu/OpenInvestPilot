"""Loopback-only SMTP and Turnstile fixtures, also usable as a standalone preview."""

import argparse
import asyncio
import json
import os
import secrets
import socketserver
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]
LOCAL = "127.0.0.1"
# https://developers.cloudflare.com/turnstile/troubleshooting/testing/
SITE = "1x00000000000000000000AA"
KEY = "1x0000000000000000000000000000000AA"

WIDGET = """
window.turnstile={
  render(el,opts){
    el.dataset.action=opts.action;
    el.dataset.theme=opts.theme;
    el.dataset.language=opts.language;
    el.textContent=opts.language.startsWith("zh")?"✓ 本机测试验证":"✓ Local test verification";
    const id=crypto.randomUUID();
    setTimeout(()=>{if(el.isConnected)opts.callback(opts.action+":"+location.hostname+":"+id)},20);
    return id;
  },
  remove(){}
};
"""


class SMTP(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(10)
        self.wfile.write(b"220 loopback\r\n")
        while line := self.rfile.readline(8192):
            cmd = line.split()[0].upper()
            if cmd == b"QUIT":
                self.wfile.write(b"221 bye\r\n")
                break
            if cmd == b"DATA":
                self.wfile.write(b"354 send\r\n")
                data = bytearray()
                while len(data) < 2_000_000:
                    part = self.rfile.readline(8192)
                    if not part:
                        return
                    if part == b".\r\n":
                        break
                    data.extend(part[1:] if part.startswith(b"..") else part)
                else:
                    return
                fake = self.server.fake
                status = fake.responses.popleft() if fake.responses else 250
                if status == 250:
                    path = fake.folder / f"{time.time_ns()}-{secrets.token_hex(4)}.eml"
                    path.write_bytes(data)
                self.wfile.write(f"{status} test response\r\n".encode())
            else:
                self.wfile.write(b"250 loopback\r\n")


class Verify(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/siteverify":
            self.send_error(404)
            return
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        token = form.get("response", [""])[0]
        action, _, rest = token.partition(":")
        hostname, _, nonce = rest.partition(":")
        fake = self.server.fake
        with fake.lock:
            valid = bool(
                nonce and form.get("secret") == [KEY] and token not in fake.used
            )
            fake.used.add(token)
        result = {"success": valid, "hostname": hostname, "action": action}
        time.sleep(fake.delay)
        try:
            self.send_response(fake.http_status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())
        except OSError:  # The timeout test closes the connection.
            pass


class Loopback:
    def __init__(self, folder):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.responses = deque()
        self.delay, self.http_status = 0, 200
        self.used, self.lock = set(), threading.Lock()
        self.smtp = socketserver.ThreadingTCPServer((LOCAL, 0), SMTP)
        self.http = ThreadingHTTPServer((LOCAL, 0), Verify)
        self.verify_url = f"http://{LOCAL}:{self.http.server_port}/siteverify"

    def settings(self, url):
        return {
            "OIP_PUBLIC_URL": url,
            "OIP_MAIL_HOST": LOCAL,
            "OIP_MAIL_PORT": str(self.smtp.server_address[1]),
            "OIP_MAIL_SECURITY": "none",
            "OIP_MAIL_FROM": "noreply@example.test",
            "OIP_MAIL_USER": "",
            "OIP_MAIL_PASSWORD": "",
            "OIP_TURNSTILE_SITE": SITE,
            "OIP_TURNSTILE_SECRET": KEY,
        }

    def __enter__(self):
        for server in (self.smtp, self.http):
            server.fake = self
            threading.Thread(
                target=server.serve_forever, args=(0.05,), daemon=True
            ).start()
        return self

    def __exit__(self, *args):
        for server in (self.smtp, self.http):
            server.shutdown()
            server.server_close()


async def serve(port, fake):
    import uvicorn
    from oip import mail
    from oip.api import accounts
    from oip.app import app
    from starlette.responses import Response

    accounts.VERIFY = fake.verify_url
    accounts.WIDGET = "/local-turnstile.js"

    async def preview(scope, receive, send):
        if scope.get("path") == accounts.WIDGET:
            return await Response(WIDGET, media_type="text/javascript")(
                scope, receive, send
            )
        await app(scope, receive, send)

    sender = asyncio.create_task(mail.watch())
    try:
        print(f"http://{LOCAL}:{port}   SMTP -> {fake.folder}", flush=True)
        config = uvicorn.Config(preview, host=LOCAL, port=port, access_log=False)
        await uvicorn.Server(config).serve()
    finally:
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)
        await mail.engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8816)
    parser.add_argument("--no-mail", action="store_true")
    parser.add_argument("--no-turnstile", action="store_true")
    args = parser.parse_args()
    root = args.directory.resolve()
    if args.port == 8790 or not 1 <= args.port <= 65535:
        parser.error("Choose an unused test port")
    root.mkdir(exist_ok=True, parents=True)
    marker = root / ".account-preview"
    if any(root.iterdir()) and not marker.is_file():
        parser.error("Use an empty directory for the synthetic preview")
    marker.touch()
    temp = root / "tmp"
    temp.mkdir(exist_ok=True)
    sys.dont_write_bytecode = True
    for key in list(os.environ):
        if key.startswith("OIP_") and key != "OIP_ENGINE_DIR":
            del os.environ[key]
    sys.path.insert(0, str(ROOT / "backend"))
    os.environ.update(
        PYTHONPATH=str(ROOT / "backend"),
        PYTHONDONTWRITEBYTECODE="1",
        TEMP=str(temp),
        TMP=str(temp),
        TMPDIR=str(temp),
        OIP_CHILD="1",
        OIP_ENV="test",
        OIP_SECRET_KEY=secrets.token_hex(32),
        OIP_COOKIE_SECURE="0",
        DATABASE_URL=f"sqlite+aiosqlite:///{root.as_posix()}/local.db",
        OIP_ENGINE_DIR=os.environ["OIP_ENGINE_DIR"],
        OIP_DATA_DIR=str(root / "market"),
        OIP_CACHE_DIR=str(root / "cache"),
        OIP_STRATEGY_DIR=str(root / "projects"),
        OIP_LOG_DIR=str(root / "logs"),
        OIP_STANDARD_START="2025-03-03",
        OIP_TIME_START="2025-03-03",
        OIP_DAILY_WORKERS="1",
        OIP_ASOF="2025-03-28",
        OIP_DISPATCH="local",
        OIP_AUTH_LIMIT="300",
    )
    for cmd in (
        ["-m", "oip.data.synthetic"],
        ["-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
        ["scripts/seed_official.py", "--fixtures"],
        ["-m", "oip.daily", "run", "--date", "2025-03-14"],
    ):
        subprocess.run([sys.executable, *cmd], cwd=ROOT, check=True)
    with Loopback(root / "mail") as fake:
        settings = fake.settings(f"http://{LOCAL}:{args.port}")
        if args.no_turnstile:
            settings["OIP_TURNSTILE_SITE"] = settings["OIP_TURNSTILE_SECRET"] = ""
        if args.no_mail:
            settings["OIP_MAIL_HOST"] = ""
        os.environ.update(settings)
        asyncio.run(serve(args.port, fake))


if __name__ == "__main__":
    main()
