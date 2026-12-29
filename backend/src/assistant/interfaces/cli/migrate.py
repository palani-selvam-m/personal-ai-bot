"""Create or update the tables in the database at DATABASE_URL. Safe to run again.

    python -m assistant.interfaces.cli.migrate
    python -m assistant.interfaces.cli.migrate --remove-files

It also moves connections that earlier versions kept in backend/data/ into the database, and
renames those files to *.moved. --remove-files deletes the renamed files. Knowledge and chats that
were saved as readable text are encrypted on the way.
"""

import asyncio
import sys
from functools import partial

from assistant.container import build_container
from assistant.domain.errors import DomainError
from assistant.infrastructure.persistence.move_files import move_files, remove_moved
from assistant.infrastructure.persistence.seal_texts import AFTER, seal_texts


async def main() -> int:
    container = build_container()
    database, folder = container.postgres, container.settings.data_dir
    try:
        done = await database.migrate({AFTER: partial(seal_texts, store=container.store)})
        moved = await move_files(
            database, container.store, folder, container.settings.teams_script()
        )
    except DomainError as error:
        print(error)
        return 1
    finally:
        await database.close()
    print(f"Done: {', '.join(done)}." if done else "Already up to date.")
    if moved:
        print("Moved to the database, encrypted:", *moved, sep="\n  ")
        print("The old files are now *.moved. Once everything works, run this with --remove-files.")
    if "--remove-files" in sys.argv[1:]:
        print(f"Old files deleted: {remove_moved(folder)}.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
