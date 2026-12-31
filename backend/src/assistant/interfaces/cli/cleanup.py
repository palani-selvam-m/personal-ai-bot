"""Shows how much in the database at DATABASE_URL is older than it is kept. Only numbers.

    python -m assistant.interfaces.cli.cleanup
    python -m assistant.interfaces.cli.cleanup --delete

Without --delete nothing is changed. Deleting cannot be undone. The app does the same once a day
with CLEANUP_ENABLED=true.
"""

import asyncio
import sys

from assistant.container import build_container
from assistant.domain.errors import DomainError


async def main() -> int:
    container = build_container()
    delete = "--delete" in sys.argv[1:]
    try:
        found = await (container.cleanup.delete() if delete else container.cleanup.report())
    except DomainError as error:
        print(error)
        return 1
    finally:
        await container.postgres.close()
    print("Deleted:" if delete else "Older than it is kept (nothing was deleted):")
    for name, count in found.items():
        print(f"  {count:>8}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
