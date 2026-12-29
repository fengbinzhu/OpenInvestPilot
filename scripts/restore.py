"""Offline restore. See docs/operations.md."""

import argparse
import asyncio
from pathlib import Path

from transfer import KEY_FILE, restore

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--key-file", type=Path, default=KEY_FILE)
    options.add_argument("--allow-plaintext", action="store_true")
    args = parser.parse_args()
    asyncio.run(restore(args.path, args.key_file, allow_plaintext=args.allow_plaintext))
