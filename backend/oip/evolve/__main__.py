"""Run evolution jobs in their own process: python -m oip.evolve"""

import asyncio

from oip.ai.credits import recovery
from oip.evolve import poll
from oip.runtime import setup


async def main():
    async with recovery():
        await poll()


if __name__ == "__main__":
    setup("evolve")
    asyncio.run(main())
