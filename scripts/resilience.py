"""Destructive recovery drill exclusively for the disposable oiprc Compose project."""

import argparse
import os
import subprocess
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values
from e2e import NEXT, START, api, completed, compose, guest_ready, register, wait


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compose-env", type=Path, required=True)
    args = parser.parse_args()
    env = dotenv_values(args.compose_env)
    port = env["OIP_PORT"]
    dc = compose(args.compose_env)
    if not (Path(env["OIP_DATA_DIR"]) / "SYNTHETIC").is_file():
        parser.error("Synthetic acceptance environments only")
    root = "http://127.0.0.1:" + port
    day = "2025-03-13"

    def docker(*parts, asof=NEXT):
        return subprocess.run(
            [*dc, *parts],
            env={**os.environ, "OIP_ASOF": asof},
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def busy():
        return (
            docker(
                "exec",
                "-T",
                "worker",
                "sh",
                "-c",
                "if test -f /outbox/busy; then echo busy; fi",
            )
            == "busy"
        )

    with httpx.Client(
        base_url=root, headers={"X-OIP": "browser"}, trust_env=False, timeout=15
    ) as c:
        assert api(c, "daily")["synthetic"]
        assert (
            docker(
                "exec", "-T", "worker", "sh", "-c", "test -f /market/SYNTHETIC && id -u"
            )
            == "10001"
        )
        register(c)
        v = api(c, "strategies/trend")

        def submit():
            job = api(
                c,
                "backtests",
                {
                    "version_id": v["version_id"],
                    "start": START,
                    "end": day,
                    "params": v["params"],
                },
                202,
            )
            return "backtests/" + job["id"]

        path = submit()
        wait(busy, 30)
        docker("kill", "-s", "SIGKILL", "worker")
        docker("start", "worker")
        completed(c, path)
        control = api(c, path + "/result")["curve"]
        print("Offline worker killed and recovered", flush=True)
        path = submit()
        wait(lambda: api(c, path)["status"] == "running", 30)
        docker("kill", "-s", "SIGKILL", "queue")
        docker("start", "queue")
        wait(lambda: api(c, path)["status"] == "failed", int(env["OIP_TIMEOUT"]) + 45)
        assert "deadline" in api(c, path)["error"]
        print("Interrupted queue job expired", flush=True)

        assert api(c, "daily")["asof"] == NEXT
        docker("up", "-d", "--no-deps", "daily", asof=day)
        wait(busy, 40)
        docker("kill", "-s", "SIGKILL", "daily", asof=day)
        assert api(c, "daily")["asof"] == NEXT
        docker("start", "daily", asof=day)
        wait(lambda: api(c, "daily")["asof"] == day)
        assert api(c, "strategies/trend/shared")["curve"] == control
        docker(
            "exec",
            "-T",
            "daily",
            "python",
            "-m",
            "oip.daily",
            "run",
            "--date",
            day,
            asof=day,
        )
        assert api(c, "strategies/trend/shared")["curve"] == control
        print("Daily interruption, retry and one-shot parity passed", flush=True)
        docker("up", "-d", "--no-deps", "api", "queue", asof=day)
        docker("restart", "nginx", asof=day)
        wait(lambda: guest_ready(port))
        try:
            docker("stop", "mysql", asof=day)
            time.sleep(4)
            assert c.get("/api/health").status_code == 503
        finally:
            docker("start", "mysql", asof=day)
        wait(lambda: guest_ready(port))
        completed(c, submit())
        assert api(c, "strategies/trend/shared")["curve"] == control
        print("MySQL reconnection and post-recovery backtest passed")


if __name__ == "__main__":
    main()
