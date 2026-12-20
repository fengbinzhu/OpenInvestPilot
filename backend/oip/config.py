import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def strategy_dir():
    return Path(os.environ["OIP_STRATEGY_DIR"]).resolve()


def secret():
    key = os.environ["OIP_SECRET_KEY"]
    if len(key) < 32:
        raise ValueError(
            "Set OIP_SECRET_KEY to a random secret of at least 32 characters"
        )
    return key.encode()
