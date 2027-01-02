"""Run evolution jobs in their own process: python -m oip.evolve"""

from oip import shutdown
from oip.ai.credits import recovery
from oip.evolve import poll
from oip.runtime import setup


async def main():
    async with recovery():
        await poll()


if __name__ == "__main__":
    setup("evolve")
    shutdown.run(main())
