"""Offline restore. See docs/operations.md."""

import argparse
import asyncio
from pathlib import Path

from transfer import restore

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    asyncio.run(restore(parser.parse_args().path))
