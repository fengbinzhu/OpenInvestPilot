"""A small shared indicator. No backup directory, key or DB access is needed."""

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")
START_HOUR = 3


def status_file():
    return Path(os.environ["OIP_BACKUP_STATUS"])


def backup_health(now=None):
    now = now or datetime.now(SHANGHAI)
    try:
        data = json.loads(status_file().read_bytes())
        state = data["status"]
        last = date.fromisoformat(data["last"]) if data.get("last") else None
        stamp = datetime.fromisoformat(data["heartbeat"])
        age = now - stamp
        valid = {"waiting", "running", "ready", "failed", "overdue"}
        if state not in valid or age < timedelta(0) or (last and last > now.date()):
            raise ValueError
        if age > timedelta(hours=3 if state == "running" else 0, minutes=3):
            state = "stale"
        elif (
            state in {"waiting", "ready"}
            and now.hour >= START_HOUR
            and last != now.date()
        ):
            state = "overdue"
        return {"status": state, "last": last.isoformat() if last else None}
    except (KeyError, TypeError, ValueError, OSError, AttributeError):
        return {"status": "unavailable", "last": None}


if __name__ == "__main__":
    raise SystemExit(
        0 if backup_health()["status"] in {"waiting", "running", "ready"} else 1
    )
