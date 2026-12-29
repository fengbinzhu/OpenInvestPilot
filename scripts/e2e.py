"""HTTP acceptance with synthetic fixtures in a disposable environment only."""

import argparse
import base64
import json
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
# The extended fixture supplies at least 120 training and 60 test sessions.
FIRST = "2025-12-09"
NEXT = "2025-12-10"
LAST = "2025-12-11"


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


def completed(client, path, seconds=150):
    def poll():
        job = api(client, path)
        if job["status"] == "failed":
            raise RuntimeError(f"{path} failed: {job['error']}")
        return job if job["status"] == "succeeded" else None

    return wait(poll, seconds)


def evolution(client, version):
    config = api(client, "evolutions")
    body = {k: config[k] for k in ("train", "test")}
    job = api(client, "versions/" + version + "/evolve", body, 202)
    return "evolutions/" + job["id"]


def finish_evolution(client, path):
    result = completed(client, path, 600)
    assert [r["n"] for r in result["items"]] == list(range(result["rounds"] + 1))
    assert any(r["score"] is not None for r in result["items"][1:])
    assert result["test_result"]["base"]["curve"]
    notices = api(client, "alerts?kind=evolve&unread=true")
    (notice,) = [r for r in notices["items"] if r["job"] == result["id"]]
    assert notice["status"] == "succeeded"
    assert api(client, "alerts/read", {"ids": [notice["id"]]})["changed"] == 1
    assert any(
        r["id"] == notice["id"] and r["seen"] for r in api(client, "alerts")["items"]
    )
    return result


def discussion(a, b):
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUB"
        "AScY42YAAAAASUVORK5CYII="
    )
    response = a.post("/api/media", content=png, headers={"Content-Type": "image/png"})
    assert response.status_code == 201
    image = response.json()["id"]
    url = "/api/media/" + image
    assert b.get(url).status_code == 404
    post = api(a, "posts", {"text": "Synthetic attachment", "media": [image]}, 201)
    shown = api(b, "posts/" + post["id"])
    assert shown["post"]["media"][0]["id"] == image and b.get(url).content == png
    api(b, "posts", {"parent_id": post["id"], "text": "Received"}, 201)
    assert api(a, "posts/" + post["id"])["post"]["replies"] == 1
    print("Forum post, reply, upload and attachment access passed", flush=True)


def exercise(base, admin, advance, test_ai=False):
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
        assert api(guest, "daily")["ai"] == test_ai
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
        comparison = api(a, f"comparison?items=b:{ids[0]},b:{ids[2]}")
        assert len(comparison["items"]) == 2 and comparison["dates"][-1] == FIRST
        assert comparison["items"][0]["nav"] != comparison["items"][1]["nav"]
        api(
            a,
            "backtests/" + ids[2],
            {"favorite": True, "memo": "Synthetic"},
            204,
            "PATCH",
        )
        assert api(a, "backtests?favorite=true")["items"][0]["id"] == ids[2]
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
            {"version_id": draft["source_id"], "amount": 100000},
            201,
        )
        assert paper["start"] == NEXT
        own = api(
            a, "papers", {"version_id": saved["version_id"], "amount": 10000}, 201
        )
        advance()
        wait(lambda: api(guest, "daily")["asof"] == NEXT)
        assert api(b, "papers/" + paper["id"])["signal"]["asof"] == NEXT
        assert api(a, "papers/" + own["id"])["signal"]["asof"] == NEXT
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

        discussion(a, b)
        if test_ai:
            reply = a.post(
                "/api/chat",
                json={
                    "messages": [{"role": "user", "text": "Adjust sizing"}],
                    "version_id": saved["version_id"],
                    "code": api(a, version + "/code")["code"],
                },
            )
            assert reply.status_code == 200
            events = [json.loads(line) for line in reply.iter_lines() if line]
            assert events[-1]["type"] == "done"
            assert any(
                e["type"] == "code" and e["code"] and not e["fault"] for e in events
            )
            assert (
                api(a, "strategies/" + draft["id"])["version_id"] == saved["version_id"]
            )
            evolved = finish_evolution(a, evolution(a, saved["version_id"]))
            print(
                "Chat, evolution and notifications passed, rounds:",
                evolved["rounds"],
                flush=True,
            )
        mine = "strategies/" + draft["id"]
        api(a, mine + "/delete", {}, 409)
        assert api(a, "papers/" + own["id"] + "/redeem", {})["closed"] == NEXT
        history = api(a, "portfolio/history?kind=cash")
        assert any(
            i["kind"] == "redeem" and i["paper"] == own["id"] for i in history["items"]
        )
        api(a, mine + "/delete", {})
        assert any(x["id"] == draft["id"] for x in api(a, "strategies/deleted"))
        api(a, mine + "/restore", {})
        assert api(a, mine)["version_id"] == saved["version_id"]
        api(a, mine + "/delete", {})
        assert api(a, mine + "/purge", {})["removed"] == 1
        api(a, mine, status=404)
        api(a, "backtests/" + ids[2], status=404)
        assert api(a, "portfolio/history?kind=cash") == history
        # Login-account deletion is a manual request in this release.
        request = api(
            b,
            "feedback",
            {"kind": "other", "text": "Delete this synthetic account"},
            201,
        )
        assert any(i["id"] == request["id"] for i in api(a, "feedback")["items"])
        token = b.cookies["oip"]
        api(b, "auth/logout", {}, 204)
        assert b.get("/api/me", headers={"Cookie": "oip=" + token}).status_code == 401
        print(
            "Redemption, trash, purge, receipt, deletion request and logout passed",
            flush=True,
        )


def compose(file):
    env = dotenv_values(file)
    project = env.get("OIP_TEST_PROJECT", "")
    if not project.startswith("oiprc-") or project.endswith(("-mig", "-restore")):
        raise ValueError("Use only a disposable oiprc test project")
    if env.get("OIP_AI_URL") and (
        not env.get("OIP_TEST_OVERRIDE") or env.get("OIP_TEST_AI") != "1"
    ):
        raise ValueError("Use a local model stub in a disposable test override only")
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
        *(["-f", env["OIP_TEST_OVERRIDE"]] if env.get("OIP_TEST_OVERRIDE") else []),
    ]


def local(root, port):
    from oip.data.synthetic import generate

    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    generate(root / "synthetic", extended=True)
    env = dict(
        os.environ,
        OIP_DB_HOST="",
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
        OIP_AI_MODEL="",
        OIP_AI_URL="",
        OIP_AI_KEY="",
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
            [*dc, "up", "-d", "--wait", "--no-deps", "api", "daily", "queue", "evolve"],
            env={**os.environ, "OIP_ASOF": NEXT},
            check=True,
        )
        run("restart", "nginx")
        wait(lambda: guest_ready(env["OIP_PORT"]))

    exercise(
        "http://127.0.0.1:" + env["OIP_PORT"],
        lambda name: run("exec", "-T", "api", "python", "-m", "oip.admin", name),
        advance,
        test_ai=env.get("OIP_TEST_AI") == "1",
    )


if __name__ == "__main__":
    main()
