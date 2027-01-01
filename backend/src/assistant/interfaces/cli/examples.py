"""Writes the rated answers whose users agreed to it into a file, to make tests of them.

    python -m assistant.interfaces.cli.examples

They are real questions and answers of real people. The file goes to `exports/`, which git ignores.
A test made of one has made-up names, records and dates: the repository is public.
"""

import asyncio
import json
import sys

from assistant.config import BACKEND_DIR
from assistant.container import build_container
from assistant.domain.errors import DomainError

FILE = BACKEND_DIR / "exports/examples.json"


async def main() -> int:
    container = build_container()
    try:
        found = await container.examples.all()
    except DomainError as error:
        print(error)
        return 1
    finally:
        await container.postgres.close()
    FILE.parent.mkdir(parents=True, exist_ok=True)
    rows = [{**vars(example), "at": example.at.isoformat()} for example in found]
    FILE.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    good = sum(example.rating == "up" for example in found)
    print(f"{good} good and {len(found) - good} bad answers are in {FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
