"""Shared between all servers of the app, in the database. Nothing of anyone is in it.

A turn is a row that runs out by itself, not a database lock: Supabase's pooler gives each
transaction another connection, and a server that stops must not keep its turn.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from assistant.infrastructure.persistence.postgres import Postgres

LASTS = 120.0  # seconds; renewed while the work goes on
CLAIM = (
    "insert into work_turns (name, holder, until) "
    "values ($1, $2, now() + make_interval(secs => $3)) "
    "on conflict (name) do update set holder = excluded.holder, until = excluded.until "
    "where work_turns.until < now() or work_turns.holder = excluded.holder returning true"
)
log = logging.getLogger("assistant")


class PostgresTurns:
    def __init__(self, database: Postgres, lasts: float = LASTS) -> None:
        self._database = database
        self._lasts = lasts

    @asynccontextmanager
    async def only(self, name: str) -> AsyncIterator[bool]:
        holder = str(uuid.uuid4())
        if not await self._claim(name, holder):
            yield False
            return
        renewing = asyncio.create_task(self._renew(name, holder))
        try:
            yield True
        finally:
            renewing.cancel()
            await asyncio.gather(renewing, return_exceptions=True)
            async with self._database.system_connection() as db:
                await db.execute(
                    "delete from work_turns where name = $1 and holder = $2", name, holder
                )

    async def spend(self, pass_id: str, seconds: float) -> bool:
        """True the first time only, whichever server is asked."""
        async with self._database.system_connection() as db:
            await db.execute("delete from used_passes where until < now()")
            return bool(await db.fetchval(
                "insert into used_passes (id, until) values ($1, now() + make_interval("
                "secs => $2)) on conflict do nothing returning true", pass_id, float(seconds),
            ))  # fmt: skip

    async def _claim(self, name: str, holder: str) -> bool:
        async with self._database.system_connection() as db:
            return bool(await db.fetchval(CLAIM, name, holder, self._lasts))

    async def _renew(self, name: str, holder: str) -> None:
        while True:
            await asyncio.sleep(self._lasts / 3)
            try:
                await self._claim(name, holder)
            except Exception as error:  # the next time may work
                log.warning("A turn was not renewed: %s", type(error).__name__)
