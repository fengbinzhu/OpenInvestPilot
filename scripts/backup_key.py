"""Create a new age identity without printing it or replacing an existing file."""

import argparse
import os
from pathlib import Path

from pyrage import x25519


def generate(file):
    fd = os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o400)
    with os.fdopen(fd, "w", encoding="ascii") as out:
        out.write(str(x25519.Identity.generate()) + "\n")
    file.chmod(0o400)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    generate(parser.parse_args().path)
