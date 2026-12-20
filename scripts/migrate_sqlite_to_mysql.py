"""Offline migrate sqlite to mysql. See docs/operations.md."""

import asyncio

from transfer import transfer

if __name__ == "__main__":
    asyncio.run(transfer(migrate=True))
