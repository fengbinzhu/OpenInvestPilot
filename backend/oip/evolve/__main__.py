"""Run evolution jobs in their own process: python -m oip.evolve"""

import asyncio

from oip.evolve import poll
from oip.runtime import setup

if __name__ == "__main__":
    setup("evolve")
    asyncio.run(poll())
