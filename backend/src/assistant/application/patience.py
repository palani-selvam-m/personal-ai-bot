"""A time limit that stands still while we wait for our own turn at the AI.

Several assistants share one request limit. Without this, those at the end of the line would be
stopped for being slow, although they had hardly begun.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from datetime import timedelta


class _Clock:
    def __init__(self, limit: asyncio.Timeout) -> None:
        self._limit = limit
        self._waiting = 0  # parallel specialists can wait at the same time
        self._left = 0.0

    def stop(self) -> None:
        self._waiting += 1
        if self._waiting == 1 and (ends := self._limit.when()) is not None:
            self._left = ends - asyncio.get_running_loop().time()
            self._set(None)

    def go_on(self) -> None:
        self._waiting -= 1
        if self._waiting == 0:
            self._set(asyncio.get_running_loop().time() + self._left)

    def _set(self, when: float | None) -> None:
        try:
            self._limit.reschedule(when)
        except RuntimeError:
            pass  # it is over already


_clocks: ContextVar[tuple[_Clock, ...]] = ContextVar("clocks", default=())


@asynccontextmanager
async def patient(working: timedelta, most: timedelta) -> AsyncIterator[None]:
    """At most `working`, not counting the wait for a turn, and `most` with it."""
    async with asyncio.timeout(most.total_seconds()):
        async with asyncio.timeout(working.total_seconds()) as limit:
            before = _clocks.set((*_clocks.get(), _Clock(limit)))
            try:
                yield
            finally:
                _clocks.reset(before)


@contextmanager
def waiting() -> Iterator[None]:
    """Around the wait for a turn: every limit it is under stands still."""
    clocks = _clocks.get()
    for clock in clocks:
        clock.stop()
    try:
        yield
    finally:
        for clock in clocks:
            clock.go_on()
