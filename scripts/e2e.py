"""HTTP acceptance with synthetic fixtures in a disposable environment only."""

import argparse
import os
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

import httpx
from dotenv import dotenv_values

PY = sys.executable
START = "2025-03-03"
FIRST = "2025-03-11"
NEXT = "2025-03-12"


def wait(fn, seconds=150):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = fn()
            if result:
                return result
        except httpx.TransportError:
            pass
        time.sleep(0.4)
    raise TimeoutError("Acceptance condition not reached")


def api(client, path, body=None, status=200, method=None):
    response = client.request(
        method or ("POST" if body is not None else "GET"), "/api/" + path, json=body
    )
    if response.status_code != status:
        raise RuntimeError(f"{path} expected {status}, got {response.status_code}")
    return response.json() if response.content else None


def register(client):
    body = {
        "username": "synthetic_" + secrets.token_hex(5),
        "password": secrets.token_urlsafe(24),
    }
    api(client, "auth/register", body, 201)
    api(client, "auth/logout", {}, 204)
    api(client, "auth/login", body)
    return body["username"]


def completed(client, path):
    def poll():
        job = api(client, path)
        if job["status"] == "failed":
            raise RuntimeError(f"{path} failed: {job['error']}")
        return job if job["status"] == "succeeded" else None

    return wait(poll)


def exercise(base, admin, advance):
    opts = {
        "base_url": base,
        "headers": {"X-OIP": "browser"},
        "timeout": 20,
        "trust_env": False,
    }
    with (
        httpx.Client(**opts) as a,
        httpx.Client(**opts) as b,
        httpx.Client(**opts) as guest,
    ):
        wait(lambda: guest.get("/api/health").status_code == 200)
        assert "OpenInvestPilot" in guest.get("/").text
        assert api(guest, "daily")["synthetic"]
        assert api(guest, "version")["version"] == "1.0.0-rc1"
        wait(lambda: api(guest, "daily")["asof"] == FIRST)
        name = register(a)
        register(b)
        admin(name)
        path = "strategies/trend"
        api(
            a, path + "/profile", {"hidden": False, "code_public": True}, method="PATCH"
        )
        assert any(v["id"] == "trend" and v["shared"] for v in api(guest, "strategies"))
        assert api(guest, path + "/shared")["curve"]
        draft = api(a, path + "/copy", {}, 201)
        url = "versions/" + draft["version_id"]
        src = api(a, url + "/code")["code"]
        saved = api(
            a,
            url + "/edit",
            {
                "note": "Synthetic sizing",
                "code": src.replace("quantity=100", "quantity=200"),
            },
            201,
        )
        version = "versions/" + saved["version_id"]
        assert "quantity=200" in api(a, version + "/code")["diff"]
        print("Accounts, shared results and version edit passed", flush=True)

        def submit(user, v):
            body = {
                "start": START,
                "end": FIRST,
                "params": v["params"],
                "version_id": v["version_id"],
            }
            api(user, "backtests", dict(body, end="2025-02-30"), 400)
            api(user, "backtests", dict(body, params={"window": -1}), 400)
            return api(user, "backtests", body, 202)["id"]

        with ThreadPoolExecutor(2) as executor:
            first = executor.submit(submit, a, draft)
            second = executor.submit(submit, b, api(b, path))
            ids = [first.result(), second.result()]
        ids.append(submit(a, saved))
        reports = []
        for client, jid in zip([a, b, a], ids):
            completed(client, "backtests/" + jid)
            reports.append(api(client, "backtests/" + jid + "/result"))
        assert reports[0]["curve"] == reports[1]["curve"]
        assert (
            reports[2]["metrics"]["trades"]
            and reports[2]["curve"] != reports[0]["curve"]
        )
        gen = api(
            a,
            "generations",
            {"pool": ["sz.000001"], "kind": "time", "constraints": "Synthetic"},
            202,
        )
        result = completed(a, "generations/" + gen["id"])
        assert result["placeholder"]
        completed(a, "backtests/" + result["backtest_id"])
        print(
            "Concurrent requests, validation, comparison and generation passed",
            flush=True,
        )
        api(b, path + "/follow", {"following": True})
        paper = api(
            b,
            "papers",
            {"version_id": draft["source_id"], "initial_cash": 1000000},
            201,
        )
        assert paper["start"] == NEXT
        advance()
        wait(lambda: api(guest, "daily")["asof"] == NEXT)
        assert api(b, "papers/" + paper["id"])["signal"]["asof"] == NEXT
        public = api(
            a,
            version + "/publish",
            {"name": "Synthetic release", "code_public": False},
            201,
        )
        page = "strategies/" + public["id"]
        api(guest, page)
        thread = "versions/" + public["version_id"] + "/comments"
        comment = api(b, thread, {"text": "Synthetic comment"}, 201)
        api(a, thread, {"text": "Synthetic reply", "parent_id": comment["id"]}, 201)
        api(a, page + "/withdraw", {})
        api(b, page, status=404)
        api(b, thread, status=404)
        print(
            "Paper close, signals, publication, replies and withdrawal passed",
            flush=True,
        )


def compose(file):
    project = dotenv_values(file).get("OIP_TEST_PROJECT", "oiprc")
    if project != "oiprc" and not project.startswith("oiprc-"):
        raise ValueError("Use only a disposable oiprc test project")
    return [
        "docker",
        "compose",
        "--project-name",
        project,
        "--env-file",
        str(file),
        "-f",
        "deploy/docker-compose.yml",
        "-f",
        "deploy/acceptance.yml",
    ]


def local(root, port):
    from oip.data.synthetic import generate

    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    generate(root / "synthetic")
    env = dict(
        os.environ,
        DATABASE_URL="sqlite+aiosqlite:///" + (root / "app.db").as_posix(),
        OIP_DATA_DIR=str(root / "synthetic"),
        OIP_STRATEGY_DIR=str(root / "strategies"),
        OIP_CACHE_DIR=str(root / "cache"),
        OIP_LOG_DIR=str(root / "logs"),
        OIP_SECRET_KEY=secrets.token_hex(32),
        OIP_STANDARD_START=START,
        OIP_TIME_START=START,
        OIP_ASOF=NEXT,
        OIP_ENV="test",
        OIP_REPLAY="0",
        OIP_COOKIE_SECURE="0",
        OIP_GENERATOR_CMD="",
        OIP_DISPATCH="local",
        OIP_COLUMNS="{}",
        OIP_BENCHMARK="sh.000300",
        OIP_SHA=subprocess.check_output(
            ["git", "-c", "safe.directory=*", "rev-parse", "HEAD"], text=True
        ).strip(),
    )

    def run(*args):
        subprocess.run([PY, *args], env=env, check=True)

    run("-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head")
    run("scripts/seed_official.py")
    run("-m", "oip.daily", "run", "--date", FIRST)
    with ExitStack() as stack:
        for module in [["oip.worker"], ["uvicorn", "oip.app:app", "--port", str(port)]]:
            proc = stack.enter_context(subprocess.Popen([PY, "-m", *module], env=env))
            stack.callback(proc.terminate)
        exercise(
            f"http://127.0.0.1:{port}",
            lambda name: run("-m", "oip.admin", name),
            lambda: run("-m", "oip.daily", "run", "--date", NEXT),
        )


def guest_ready(port):
    return (
        httpx.get(
            "http://127.0.0.1:" + port + "/api/health", trust_env=False
        ).status_code
        == 200
    )


def main():
    p = argparse.ArgumentParser()
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--sqlite", type=Path)
    group.add_argument("--compose-env", type=Path)
    p.add_argument("--port", type=int, default=8785)
    args = p.parse_args()
    if args.sqlite:
        return local(args.sqlite, args.port)
    env = dotenv_values(args.compose_env)
    if (
        not (Path(env["OIP_DATA_DIR"]) / "SYNTHETIC").is_file()
        or env.get("OIP_ASOF") != FIRST
    ):
        p.error("Use a disposable synthetic Compose environment capped at " + FIRST)
    dc = compose(args.compose_env)

    def run(*args):
        subprocess.run([*dc, *args], check=True)

    def advance():
        # Move the feed cap together for all readers and let watch pick up the session.
        subprocess.run(
            [*dc, "up", "-d", "--wait", "--no-deps", "api", "daily", "queue"],
            env={**os.environ, "OIP_ASOF": NEXT},
            check=True,
        )
        run("restart", "nginx")
        wait(lambda: guest_ready(env["OIP_PORT"]))

    exercise(
        "http://127.0.0.1:" + env["OIP_PORT"],
        lambda name: run("exec", "-T", "api", "python", "-m", "oip.admin", name),
        advance,
    )


if __name__ == "__main__":
    main()
