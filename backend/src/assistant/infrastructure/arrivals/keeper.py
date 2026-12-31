"""Looks after the watched accounts: begins, renews, and checks those that have been quiet."""

import asyncio
import logging
from collections.abc import Sequence
from datetime import UTC, datetime

from assistant.application.ports.arrivals import ArrivalRegistry, Due
from assistant.application.ports.turns import Turns
from assistant.application.use_cases.notice_arrivals import NoticeArrivals
from assistant.domain.entities.arrival import Channel

FIRST_AFTER = 15  # seconds after the start
EVERY = 60
AT_ONCE = 3  # accounts. The database has few connections, and the pages need them too
log = logging.getLogger("assistant")


class Keeper:
    def __init__(
        self,
        notice: NoticeArrivals,
        registry: ArrivalRegistry,
        channels: Sequence[Channel],  # those that are set up
        turns: Turns | None,
    ) -> None:
        self._notice = notice
        self._registry = registry
        self.channels = channels
        self._turns = turns
        self._task: asyncio.Task | None = None

    def open(self) -> None:
        if self.channels and self._turns:
            self._task = asyncio.create_task(self._always())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _always(self) -> None:
        await asyncio.sleep(FIRST_AFTER)
        while True:
            try:
                async with self._turns.only("watches") as mine:
                    if mine:  # otherwise another server does it
                        await self.round()
            except Exception as error:
                log.warning("Looking after new messages failed: %s", type(error).__name__)
            await asyncio.sleep(EVERY)

    async def round(self) -> None:
        places = asyncio.Semaphore(AT_ONCE)

        async def one(due: Due) -> None:
            async with places:
                try:
                    await self._notice.keep_up(due)
                except Exception as error:  # the others are looked after all the same
                    log.warning("New messages of %s: %s", due.channel, type(error).__name__)

        due = await self._registry.due(self.channels, datetime.now(UTC))
        await asyncio.gather(*(one(item) for item in due))
