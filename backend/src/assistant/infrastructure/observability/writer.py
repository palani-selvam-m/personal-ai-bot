"""Saves traces in the background, so that no answer waits for it or fails with it."""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from assistant.domain.entities.trace import Step, Trace
from assistant.infrastructure.observability.langfuse import Langfuse
from assistant.infrastructure.persistence.traces import PostgresTraces

MAX_WAITING = 1000  # traces; after that the newest are lost rather than filling the memory
AT_ONCE = 50
RETRY_AFTER = 30  # seconds
CLOSING = 3  # seconds
TELL_AFTER = 10  # seconds: many requests at once are one piece of news
A_DAY = 24 * 3600
log = logging.getLogger("assistant")


@dataclass
class _Entry:
    trace: Trace
    steps: list[Step] = field(default_factory=list)
    over: bool = False


class TraceWriter:
    """The sink. Until it is opened, as in tests and on the command line, it drops everything."""

    def __init__(
        self,
        store: PostgresTraces,
        langfuse: Langfuse,
        on_saved: Callable[[], None] = lambda: None,
    ) -> None:
        self._store = store
        self._langfuse = langfuse
        self._waiting: deque[_Entry] = deque()
        self._sending: deque[_Entry] = deque()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._something = asyncio.Event()
        self._to_send = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self._cleaned = 0.0
        self._on_saved = on_saved
        self._telling: asyncio.TimerHandle | None = None
        self.lost = 0  # since the app started

    def open(self) -> None:
        if not self._store.configured:
            return
        self._loop = asyncio.get_running_loop()
        self._tasks = [asyncio.create_task(self._save_all())]
        if self._langfuse.configured:
            self._tasks.append(asyncio.create_task(self._send_all()))

    def begun(self, trace: Trace) -> None:
        self._put(_Entry(trace))

    def ended(self, trace: Trace, steps: list[Step]) -> None:
        self._put(_Entry(trace, steps, over=True))

    def _put(self, entry: _Entry) -> None:
        """Also called from other threads: some routes run in one."""
        if self._loop is None:
            return
        if len(self._waiting) >= MAX_WAITING:
            self.lost += 1
            return
        self._waiting.append(entry)
        self._loop.call_soon_threadsafe(self._something.set)

    async def _save_all(self) -> None:
        await self._quietly(self._store.interrupted(), "Marking interrupted traces")
        while True:
            await self._something.wait()
            self._something.clear()
            while self._waiting:
                if not await self._save_some():
                    await asyncio.sleep(RETRY_AFTER)
            if time.monotonic() - self._cleaned > A_DAY or not self._cleaned:
                self._cleaned = time.monotonic()
                await self._quietly(self._store.clean(), "Deleting old traces")

    async def _save_some(self) -> bool:
        some = [self._waiting[i] for i in range(min(AT_ONCE, len(self._waiting)))]
        if not await self._quietly(
            self._store.save([(e.trace, e.steps) for e in some]), "Saving traces"
        ):
            return False
        if self._telling is None and self._loop:
            self._telling = self._loop.call_later(TELL_AFTER, self._tell)
        for entry in some:
            self._waiting.popleft()
            if self._langfuse.configured and entry.over and entry.trace.ai_calls:
                if len(self._sending) < MAX_WAITING:
                    self._sending.append(entry)
                    self._to_send.set()
        return True

    def _tell(self) -> None:
        self._telling = None
        self._on_saved()

    async def _send_all(self) -> None:
        while True:
            await self._to_send.wait()
            self._to_send.clear()
            while self._sending:
                entry = self._sending[0]
                if not await self._langfuse.send(entry.trace, entry.steps):
                    await asyncio.sleep(RETRY_AFTER)
                    if len(self._sending) < AT_ONCE:
                        continue  # try this one again
                self._sending.popleft()

    @staticmethod
    async def _quietly(work, what: str) -> bool:
        try:
            await work
            return True
        except Exception as error:
            log.warning("%s failed: %s", what, type(error).__name__)
            return False

    async def close(self) -> None:
        """Waits a little for what is still to be written."""
        if self._loop is None:
            return
        try:
            async with asyncio.timeout(CLOSING):
                while self._waiting or self._sending:
                    await asyncio.sleep(0.05)
        except TimeoutError:
            log.warning("%d traces were not saved", len(self._waiting))
        self._loop = None
        if self._telling:
            self._telling.cancel()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
