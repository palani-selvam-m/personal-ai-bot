"""New Teams messages of everyone who wants to hear of them.

Microsoft announces nothing for personal accounts, so somebody has to look. One small Node process
does it for all users, with the connector's own code; a process for each would be too much.
"""

import asyncio
import itertools
import json
import logging
import random
import subprocess
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from threading import Thread

from assistant.application.ports.arrivals import ArrivalRegistry
from assistant.application.ports.turns import Turns
from assistant.application.use_cases.notice_arrivals import NoticeArrivals
from assistant.domain.errors import DomainError
from assistant.infrastructure.arrivals.teams_feed import TeamsFeed

PROGRAM = Path(__file__).with_name("teams_watch.mjs")
LONGEST = 60  # seconds for one answer; the program itself gives up sooner
UNSUPPORTED = "This version of the Teams connector is not supported. See README."
log = logging.getLogger("assistant")


class TeamsProcess:
    """The Node process: started when it is first needed, and again if it ends.

    Its answers are read in a thread, because not every event loop on Windows knows processes."""

    def __init__(self, script: str) -> None:
        core = Path(script).with_name("core") / "teams.js" if script else None
        self._core = core if core and core.is_file() else None
        self.usable = self._core is not None
        self._process: subprocess.Popen | None = None
        self._waiting: dict[int, asyncio.Future[dict]] = {}
        self._numbers = itertools.count(1)
        self._starting = asyncio.Lock()
        self._writing = asyncio.Lock()

    async def ask(self, do: str, **about) -> dict:
        """The answer, with `found` or the kind of `problem`."""
        async with self._starting:
            if self._process is None or self._process.poll() is not None:
                await self._start()
            process = self._process
        number = next(self._numbers)
        self._waiting[number] = asyncio.get_running_loop().create_future()
        try:
            line = json.dumps({"id": number, "do": do, **about}) + "\n"
            async with asyncio.timeout(LONGEST):
                async with self._writing:
                    await asyncio.to_thread(_write, process, line)
                return await self._waiting[number]
        finally:
            del self._waiting[number]

    async def close(self) -> None:
        process, self._process = self._process, None
        if process:
            process.kill()
            await asyncio.to_thread(process.wait)

    async def _start(self) -> None:
        if not self.usable:
            raise DomainError(UNSUPPORTED)
        process = await asyncio.to_thread(
            subprocess.Popen,
            ["node", str(PROGRAM), str(self._core.resolve())],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            async with asyncio.timeout(LONGEST):
                said = json.loads(await asyncio.to_thread(process.stdout.readline) or "{}")
        except BaseException:
            process.kill()
            raise
        if not said.get("ready"):
            process.kill()
            self.usable = False
            log.warning("New Teams messages are off: the connector is another version.")
            raise DomainError(UNSUPPORTED)
        self._process = process
        loop = asyncio.get_running_loop()
        Thread(target=self._read, args=(process, loop), daemon=True).start()

    def _read(self, process: subprocess.Popen, loop: asyncio.AbstractEventLoop) -> None:
        with suppress(RuntimeError):  # the event loop has ended
            try:
                for line in process.stdout:
                    loop.call_soon_threadsafe(self._answered, json.loads(line))
            except ValueError as error:
                log.warning("The Teams process said something odd: %s", type(error).__name__)
            process.kill()
            loop.call_soon_threadsafe(self._ended, process)

    def _answered(self, reply: dict) -> None:
        waiting = self._waiting.get(reply["id"])
        if waiting and not waiting.done():
            waiting.set_result(reply)

    def _ended(self, process: subprocess.Popen) -> None:
        if self._process not in (process, None):
            return  # there is a new one already
        for waiting in self._waiting.values():
            if not waiting.done():
                waiting.set_exception(ConnectionError("The Teams process has ended."))


def _write(process: subprocess.Popen, line: str) -> None:
    process.stdin.write(line)
    process.stdin.flush()


OFTEN = 30  # seconds between two looks, while the user has the app open
SELDOM = 180  # otherwise
SLOWEST = 300  # after failures
TICK = 5
LIST_EVERY = 15  # seconds
KNOWN_FOR = 300  # seconds until it is checked again that someone may use the app
AT_ONCE = 10  # accounts
GIVE_UP = 3  # failures in a row, before the user is told


class TeamsWatch:
    """Asks for each account whether anything is newer than last time: one request. Only then is
    what is new read, saved and told, like for any other channel."""

    def __init__(
        self,
        process: TeamsProcess,
        notice: NoticeArrivals,
        registry: ArrivalRegistry,
        turns: Turns | None,
        feed_of: Callable[[str], Awaitable[TeamsFeed | None]],
        looking: Callable[[str], bool],  # whether the user has the app open
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._process = process
        self._notice = notice
        self._registry = registry
        self._turns = turns
        self._feed_of = feed_of
        self._looking = looking
        self._clock = clock
        self._accounts: dict[str, _Account] = {}
        self._listed = -float(LIST_EVERY)
        self._places = asyncio.Semaphore(AT_ONCE)
        self._task: asyncio.Task | None = None
        self._looks: set[asyncio.Task] = set()

    def open(self) -> None:
        if self._process.usable and self._turns:
            self._task = asyncio.create_task(self._always())

    async def close(self) -> None:
        for task in (tasks := [t for t in (self._task, *self._looks) if t]):
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._process.close()

    async def _always(self) -> None:
        while True:
            try:
                async with self._turns.only("teams watch") as mine:
                    while mine:  # otherwise another server does it
                        await self.begin_due()
                        await asyncio.sleep(TICK)
            except Exception as error:
                log.warning("Looking for new Teams messages failed: %s", type(error).__name__)
            await asyncio.sleep(SLOWEST / 5)

    async def begin_due(self) -> list[asyncio.Task]:
        """Begins to look at every account whose time has come. A slow one holds up no other."""
        now = self._clock()
        if now - self._listed >= LIST_EVERY:
            self._listed = now
            # New ones are spread out, so that not everyone is looked at in the same moment.
            self._accounts = {
                u: self._accounts.get(u) or _Account(now - random.uniform(0, OFTEN))
                for u in await self._registry.watching("teams")
            }
        begun = []
        for user_id, account in self._accounts.items():
            if account.busy or now - account.looked < account.wait(self._looking(user_id)):
                continue
            account.busy = True
            task = asyncio.create_task(self._one(user_id, account))
            self._looks.add(task)
            task.add_done_callback(self._looks.discard)
            begun.append(task)
        return begun

    async def _one(self, user_id: str, account: "_Account") -> None:
        async with self._places:
            now = account.looked = self._clock()
            try:
                if now - account.checked >= KNOWN_FOR:
                    account.feed, account.checked = await self._feed_of(user_id), now
                if account.feed is None:
                    return
                newest = await account.feed.newest()
                if newest != account.newest:
                    await self._notice.look(user_id, "teams")
                    account.newest = newest
                account.failures = 0
            except Exception as error:
                account.failures += 1
                log.info("Teams was not reached: %s", type(error).__name__)
                # The usual look fails too, which notes the problem for the user. From then on the
                # keeper tries, every few minutes, until it works again.
                if isinstance(error, DomainError) or account.failures >= GIVE_UP:
                    with suppress(Exception):
                        await self._notice.look(user_id, "teams")
            finally:
                account.busy = False


class _Account:
    def __init__(self, looked: float) -> None:
        self.looked = looked
        self.checked = -float(KNOWN_FOR)
        self.feed: TeamsFeed | None = None
        self.newest = -1
        self.failures = 0
        self.busy = False

    def wait(self, looking: bool) -> float:
        usual = OFTEN if looking else SELDOM
        return min(usual * 2**self.failures, max(SLOWEST, usual))
