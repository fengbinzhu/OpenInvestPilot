"""Run the production TLS proxy with two successive synthetic API containers.

Requires a Linux CPython 3.13 virtual environment with the project dependencies
and pre-pulled base images. No published ports, production env or origin certs.
"""

import argparse
import os
import re
import secrets
import subprocess
import sys
import sysconfig
import time
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def docker(*args, optional=False):
    reply = subprocess.run(
        ["docker", *args], timeout=60, capture_output=True, check=False
    )
    if reply.returncode:
        if optional:
            return ""
        # Docker errors can include the complete invocation. Log only the phase.
        raise RuntimeError(f"Docker {args[0]} failed with exit {reply.returncode}")
    return reply.stdout.decode().strip()


def prepare(tmp):
    (tmp / "data").mkdir()
    (tmp / "certs").mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp),
        "TMPDIR": str(tmp),
        "PYTHONDONTWRITEBYTECODE": "1",
        "OIP_CHILD": "1",
        "OIP_ENV": "test",
        "PYTHONPATH": str(ROOT / "backend"),
        "OIP_DATA_DIR": str(tmp / "data"),
        "OIP_STRATEGY_DIR": str(tmp / "strategies"),
        "OIP_CACHE_DIR": str(tmp / "cache"),
        "OIP_ENGINE_DIR": os.environ["OIP_ENGINE_DIR"],
        "DATABASE_URL": "sqlite+aiosqlite:///" + str(tmp / "test.db"),
    }
    for args in (
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=edge",
            "-addext",
            "subjectAltName=DNS:edge",
            "-keyout",
            str(tmp / "certs/key.pem"),
            "-out",
            str(tmp / "certs/test.crt"),
        ],
        [sys.executable, "-m", "oip.data.synthetic"],
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            "backend/alembic.ini",
            "upgrade",
            "head",
        ],
    ):
        subprocess.run(
            args, cwd=ROOT, env=env, timeout=60, capture_output=True, check=True
        )
    (tmp / "certs/key.pem").chmod(0o600)


def verify(image):
    if sys.version_info[:2] != (3, 13) or not os.getuid():
        raise SystemExit("Use CPython 3.13 as a non-root user")
    name = "oip-proxy-test-" + secrets.token_hex(5)
    engine = Path(os.environ["OIP_ENGINE_DIR"]).resolve()
    dependencies = Path(sysconfig.get_path("purelib")).resolve()
    if not re.fullmatch("[0-9a-f]{64}", engine.name):
        raise SystemExit("A versioned local engine directory is required")
    with TemporaryDirectory(prefix="oip-proxy-") as folder:
        tmp = Path(folder).resolve()
        prepare(tmp)
        network = docker("network", "create", "--internal", name)
        containers = {}

        def start(service, alias, *rest):
            cid = docker(
                "run",
                "--rm",
                "--detach",
                "--pull=never",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--tmpfs",
                "/tmp:mode=1777,size=64m",
                "--network",
                name,
                "--network-alias",
                alias,
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "--name",
                name + "-" + service,
                *rest,
            )
            containers[service] = cid
            return cid

        def stop(key):
            docker("stop", "-t", "5", containers.pop(key), optional=True)

        def address(cid):
            return docker(
                "inspect",
                "-f",
                "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",
                cid,
            )

        def api_service(marker):
            script = """import os,secrets,uvicorn
os.environ["OIP_SECRET_KEY"]=secrets.token_urlsafe(48)
uvicorn.run("oip.app:app",host="0.0.0.0",port=8000,access_log=False)
"""
            env = {
                "OIP_CHILD": "1",
                "OIP_ENV": "test",
                "OIP_COOKIE_SECURE": "1",
                "OIP_SHA": marker,
                "OIP_DATA_DIR": "/test/data",
                "OIP_STRATEGY_DIR": "/test/strategies",
                "OIP_CACHE_DIR": "/test/cache",
                "OIP_ENGINE_DIR": "/engine/" + engine.name,
                "PYTHONPATH": "/app/backend:/deps",
                "PYTHONDONTWRITEBYTECODE": "1",
                "OPENBLAS_NUM_THREADS": "1",
                "DATABASE_URL": "sqlite+aiosqlite:////test/test.db",
            }
            return start(
                "api",
                "api",
                "-w",
                "/app",
                "-v",
                f"{ROOT}/backend:/app/backend:ro",
                "-v",
                f"{ROOT}/web:/app/web:ro",
                "-v",
                f"{ROOT}/index.html:/app/index.html:ro",
                "-v",
                f"{dependencies}:/deps:ro",
                "-v",
                f"{engine}:/engine/{engine.name}:ro",
                "-v",
                f"{tmp}/data:/test/data:ro",
                "-v",
                f"{tmp}/test.db:/test/test.db",
                "-v",
                f"{tmp}/certs/test.crt:/test/test.crt:ro",
                "--tmpfs",
                "/test:mode=1777,size=64m",
                *[v for k, value in env.items() for v in ("-e", k + "=" + value)],
                image,
                "python",
                "-c",
                script,
            )

        def upstream(cid, marker):
            # Poll inside the isolated network and verify the new app's own version.
            probe = """import http.client,json,ssl,sys,time
context=ssl.create_default_context(cafile='/test/test.crt')
def get(through_proxy):
    conn=http.client.HTTPSConnection('edge',8443,timeout=2,context=context) if through_proxy else http.client.HTTPConnection('127.0.0.1',8000,timeout=2)
    try:
        conn.request('GET','/api/version')
        answer=conn.getresponse()
        if answer.status!=200:return False
        if through_proxy:
            assert answer.getheader('X-Frame-Options')=='DENY'
            assert answer.getheader('Server')=='nginx'
        return json.loads(answer.read())['sha']==sys.argv[1]
    except OSError:return False
    finally:conn.close()
for proxy in (False,True):
    start=time.monotonic()
    while not get(proxy):
        if time.monotonic()-start>18:raise SystemExit(2)
        time.sleep(0.10)
    print(round(time.monotonic()-start,3))
"""
            times = docker("exec", cid, "python", "-c", probe, marker).splitlines()
            return [float(s) for s in times]

        try:
            first = api_service("a" * 40)
            old = address(first)
            edge = start(
                "edge",
                "edge",
                "-v",
                f"{ROOT}/deploy/nginx-tls.conf:/etc/nginx/nginx.conf:ro",
                "-v",
                f"{tmp}/certs/test.crt:/certs/fullchain.pem:ro",
                "-v",
                f"{tmp}/certs/key.pem:/certs/privkey.pem:ro",
                "--entrypoint",
                "nginx",
                "nginx:alpine",
                "-g",
                "daemon off;",
            )
            started = docker("inspect", "-f", "{{.State.StartedAt}}", edge)
            upstream(first, "a" * 40)
            then = time.monotonic()
            stop("api")
            start("occupy", "reserved", "--entrypoint", "sleep", "nginx:alpine", "90")
            second = api_service("b" * 40)
            assert (
                old and address(second) and old != address(second) and first != second
            )
            ready, delay = upstream(second, "b" * 40)
            total = time.monotonic() - then
            docker(
                "exec",
                second,
                "python",
                "-c",
                """import http.client,ssl
tls=ssl.create_default_context(cafile='/test/test.crt')
for route, status in [('/api/health',200),('/api/auth/google/callback',303),('/api/ai/openrouter/callback',303),('/api/mail/unsubscribe',400)]:
    conn=http.client.HTTPSConnection('edge',8443,timeout=5,context=tls)
    conn.request('GET',route)
    resp=conn.getresponse()
    assert resp.status==status
    assert resp.getheader('X-Frame-Options')=='DENY'
    assert resp.getheader('Referrer-Policy')=='no-referrer'
    policy=resp.getheader('Content-Security-Policy')
    assert "frame-ancestors 'none'" in policy
    if route.endswith('unsubscribe'):assert "form-action 'self'" in policy
    if status==303:assert resp.getheader('Location').startswith('/?')
    resp.read()
    conn.close()
""",
            )
            assert docker("inspect", "-f", "{{.State.StartedAt}}", edge) == started
            assert docker("inspect", "-f", "{{.RestartCount}}", edge) == "0"
            print(
                "IP changed, API version changed, TLS headers intact, nginx restarts 0"
            )
            print(
                f"recreation to first response {total:.3f}s, new API startup probe {ready:.3f}s, proxy after API ready {delay:.3f}s"
            )
        finally:
            for key in list(containers):
                stop(key)
            docker("network", "rm", network)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--python-image", default="python:3.13-slim-trixie")
    verify(parser.parse_args().python_image)
