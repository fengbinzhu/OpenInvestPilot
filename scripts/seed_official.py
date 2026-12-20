import asyncio

from oip.db import engine
from oip.projects import seed


async def main():
    try:
        await seed()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
