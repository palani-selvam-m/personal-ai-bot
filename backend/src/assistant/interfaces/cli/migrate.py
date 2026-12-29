"""Create or update the memory tables in the database at DATABASE_URL. Safe to run again.

    python -m assistant.interfaces.cli.migrate
"""

import asyncio
import sys

from assistant.container import build_container
from assistant.domain.errors import DomainError


async def main() -> int:
    database = build_container().postgres
    try:
        done = await database.migrate()
    except DomainError as error:
        print(error)
        return 1
    finally:
        await database.close()
    print(f"Done: {', '.join(done)}." if done else "Already up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
