"""Offline backup. See docs/operations.md."""

import argparse
import asyncio
from pathlib import Path

from transfer import KEY_FILE, backup

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--key-file", type=Path, default=KEY_FILE)
    options.add_argument("--no-encrypt", action="store_true")
    args = parser.parse_args()
    asyncio.run(backup(args.path, args.key_file, no_encrypt=args.no_encrypt))
