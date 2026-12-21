import argparse
import asyncio

from oip.db import engine
from oip.projects import seed


async def main():
    try:
        parser = argparse.ArgumentParser()
        parser.add_argument("--source")
        count = await seed(parser.parse_args().source)
        print(f"Registered {count} strategies")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
