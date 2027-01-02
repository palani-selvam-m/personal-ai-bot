"""The open pages of everyone, in the memory of this one process.

With several servers, something like Redis has to carry the news between them. It would take the
place of this class, behind the same port.
"""

import asyncio
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from threading import Lock

from assistant.application.ports.live import RunPart, Topic
from assistant.domain.entities.run import Run

MAX_WAITING = 2000  # parts of answers that a page has not taken yet


class Connection:
    """One open page. Used on the event loop it was opened on only."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._topics: dict[Topic, None] = {}  # each once, however often it changed
        self._runs: deque[RunPart | Run] = deque()
        self._something = asyncio.Event()
        self._lost = False

    def add_topic(self, topic: Topic) -> None:
        self._topics[topic] = None
        self._something.set()

    def add_run(self, part: RunPart | Run) -> None:
        if len(self._runs) >= MAX_WAITING:
            self.end()  # it comes back and is told afresh how things stand
            return
        self._runs.append(part)
        self._something.set()

    def end(self) -> None:
        self._lost = True
        self._something.set()

    async def next(self, seconds: float) -> tuple[list[Topic], list[RunPart | Run]] | None:
        """What is new, or nothing if that takes longer than this. None: it is over."""
        try:
            async with asyncio.timeout(seconds):
                await self._something.wait()
        except TimeoutError:
            return [], []
        self._something.clear()
        if self._lost:
            return None
        topics, runs = list(self._topics), list(self._runs)
        self._topics.clear()
        self._runs.clear()
        return topics, runs


class LiveHub:
    def __init__(self) -> None:
        self._open: dict[str, set[Connection]] = {}
        self._lock = Lock()  # some routes run in threads
        self._closed = False

    @contextmanager
    def connect(self, user_id: str) -> Iterator[Connection]:
        connection = Connection()
        with self._lock:
            self._open.setdefault(user_id, set()).add(connection)
            if self._closed:
                connection.end()
        try:
            yield connection
        finally:
            with self._lock:
                self._open[user_id].discard(connection)
                if not self._open[user_id]:
                    del self._open[user_id]

    def is_open(self, user_id: str) -> bool:
        """Whether the user has a page open."""
        with self._lock:
            return user_id in self._open

    def online(self) -> int:
        """How many people have a page open."""
        with self._lock:
            return len(self._open)

    def changed(self, user_id: str, topic: Topic) -> None:
        self._each(user_id, lambda connection: connection.add_topic(topic))

    def everyone(self, topic: Topic) -> None:
        with self._lock:
            connections = [c for mine in self._open.values() for c in mine]
        self._tell(connections, lambda connection: connection.add_topic(topic))

    def run(self, user_id: str, part: RunPart | Run) -> None:
        self._each(user_id, lambda connection: connection.add_run(part))

    def close(self) -> None:
        """Lets every page go. They come back by themselves once there is a server again."""
        with self._lock:
            self._closed = True
            connections = [c for mine in self._open.values() for c in mine]
        self._tell(connections, Connection.end)

    def _each(self, user_id: str, tell: Callable[[Connection], None]) -> None:
        with self._lock:
            connections = list(self._open.get(user_id, ()))
        self._tell(connections, tell)

    @staticmethod
    def _tell(connections: list[Connection], tell: Callable[[Connection], None]) -> None:
        try:
            here = asyncio.get_running_loop()
        except RuntimeError:
            here = None
        for connection in connections:
            if connection.loop is here:
                tell(connection)
                continue
            try:
                connection.loop.call_soon_threadsafe(tell, connection)
            except RuntimeError:
                pass  # its loop has just ended, and the page with it
