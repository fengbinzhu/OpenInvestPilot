"""Offline backup. See docs/operations.md."""

import argparse
import asyncio
from pathlib import Path

from transfer import backup

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    asyncio.run(backup(parser.parse_args().path))
