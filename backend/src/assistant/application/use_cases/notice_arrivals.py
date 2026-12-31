"""Notices new messages in the accounts of all users.

A notification only says that something has changed. What is new is read from where we were, so
hearing the same twice, late or not at all does no harm: the next look finds everything.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from assistant.application.ports.arrivals import (
    ArrivalRegistry,
    ArrivalStore,
    CursorLost,
    Due,
    Feed,
    News,
    SignInEnded,
)
from assistant.domain.entities.arrival import Arrival, Channel, Watch
from assistant.domain.errors import DomainError
from assistant.domain.policies.arrivals import not_chosen

QUIET = timedelta(minutes=30)  # without a notification, then we look ourselves
TRY_AGAIN = timedelta(minutes=5)
RENEW = timedelta(days=1)  # Google and Microsoft forget us after 7 days
ENDED = timedelta(days=1)  # signing in again begins at once
NOT_READY = timedelta(hours=1)  # someone who may not use the app at the moment
PROBLEM = "New messages could not be checked just now. This is tried again by itself."
log = logging.getLogger("assistant")


@dataclass(frozen=True)
class Inbox:
    """What belongs to one user."""

    store: ArrivalStore
    feeds: Mapping[Channel, Feed]


class NoticeArrivals:
    def __init__(
        self,
        registry: ArrivalRegistry,
        inbox_of: Callable[[str], Awaitable[Inbox | None]],  # None: they may not use the app now
        came: Callable[[str, Sequence[Arrival]], Awaitable[None]] | None = None,
    ) -> None:
        self._came = came  # for what waits for a message. The same one may come more than once
        self._registry = registry
        self._inbox_of = inbox_of
        self._locks: dict[Due, asyncio.Lock] = {}
        self._asked: set[Due] = set()  # something changed that nobody has begun to read

    async def heard(self, channel: Channel, lookup: str) -> None:
        """A service says that something changed. Fails only if not even that could be noted."""
        for user_id in await self._registry.users_of(channel, lookup):
            await self.look(user_id, channel)

    async def look(self, user_id: str, channel: Channel) -> None:
        """Reads what is new. One at a time for each account; many requests become one."""
        item = Due(user_id, channel)
        self._asked.add(item)
        async with self._locks.setdefault(item, asyncio.Lock()):
            if item not in self._asked:
                return  # whoever was before us began after we asked
            self._asked.discard(item)
            try:
                await self._look(item)
            except BaseException:
                self._asked.add(item)  # for those who wait behind us
                raise

    async def _look(self, item: Due) -> None:
        found = await self._ready(item)
        if not found:
            return
        store, feed = found
        watch = (await store.watches()).get(item.channel)
        if watch and watch.on and watch.cursor:
            await self._trying(item, store, self._read(item, store, feed, watch))

    async def _read(
        self, item: Due, store: ArrivalStore, feed: Feed, watch: Watch
    ) -> None:
        channel = item.channel
        try:
            news = await feed.since(watch.cursor)
        except CursorLost:
            begun = await feed.begin()
            now = datetime.now(UTC)
            gap = Arrival(
                channel, f"gap-{now:%Y%m%d%H%M}", "", "gap", "",
                "Some messages may be missing here",
                "The app could not follow this account for a while. Look into it yourself.",
                "", now,
            )  # fmt: skip
            news = News([gap], begun.cursor)
        await store.keep(channel, news, QUIET)
        if self._came and news.arrivals:
            try:
                await self._came(item.user_id, news.arrivals)
            except Exception as error:  # whatever waits looks again by itself
                log.warning("A new message woke nobody: %s", type(error).__name__)

    async def keep_up(self, due: Due) -> None:
        """Begins or renews the watch of an account if need be, and looks into it."""
        found = await self._ready(due)
        if not found:
            await self._registry.postpone(due, NOT_READY)
            return
        store, feed = found
        watch = (await store.watches()).get(due.channel) or not_chosen(due.channel)
        if not watch.on:
            return
        old = watch.renewed_at is None or datetime.now(UTC) - watch.renewed_at > RENEW
        if old or not watch.cursor:
            await self._trying(due, store, self._begin(due.channel, store, feed, watch.lookup))
        await self.look(due.user_id, due.channel)

    async def _begin(
        self, channel: Channel, store: ArrivalStore, feed: Feed, before: str
    ) -> None:
        begun = await feed.begin()
        await store.begun(channel, begun, afresh=begun.lookup != before)

    async def turn(self, user_id: str, channel: Channel, on: bool) -> None:
        """The user's own choice. What came while it was off is not told later."""
        inbox = await self._inbox_of(user_id)
        if not inbox:
            return
        if not on:
            await self._end(user_id, channel, inbox)
        await inbox.store.turn(channel, on)
        if on:
            await self.keep_up(Due(user_id, channel))

    async def connected(self, user_id: str, channel: Channel) -> None:
        """Just signed in, for the first time or again. Asked anew, as it may be another account."""
        try:
            found = await self._ready(Due(user_id, channel))
            if not found:
                return
            store, feed = found
            watch = (await store.watches()).get(channel) or not_chosen(channel)
            if watch.on:
                item = Due(user_id, channel)
                await self._trying(item, store, self._begin(channel, store, feed, watch.lookup))
                await self.look(user_id, channel)
        except Exception as error:
            log.warning("Watching %s was not begun: %s", channel, type(error).__name__)

    async def disconnecting(self, user_id: str, channel: Channel) -> None:
        """Call it while the account is still connected. Never stands in the way of that."""
        try:
            if inbox := await self._inbox_of(user_id):
                await self._end(user_id, channel, inbox)
                await inbox.store.forget(channel)
        except Exception as error:
            log.warning("Watching %s was not ended: %s", channel, type(error).__name__)

    async def _end(self, user_id: str, channel: Channel, inbox: Inbox) -> None:
        feed = inbox.feeds.get(channel)
        watch = (await inbox.store.watches()).get(channel)
        if not feed or not feed.connected or not watch or not watch.lookup:
            return
        others = set(await self._registry.users_of(channel, watch.lookup)) - {user_id}
        if others:
            return  # they have connected the same mailbox, and would hear nothing any more
        try:
            await feed.end()
        except Exception as error:  # it ends by itself after some days
            log.info("%s was not told to stop: %s", channel, type(error).__name__)

    async def _ready(self, item: Due) -> tuple[ArrivalStore, Feed] | None:
        inbox = await self._inbox_of(item.user_id)
        feed = inbox and inbox.feeds.get(item.channel)
        return (inbox.store, feed) if feed and feed.connected else None

    async def _trying(self, item: Due, store: ArrivalStore, work: Awaitable[None]) -> None:
        """Whatever goes wrong with one account is noted there and tried again later."""
        try:
            await work
        except Exception as error:
            log.warning("New messages of %s: %s", item.channel, type(error).__name__)
            said = str(error) if isinstance(error, DomainError) else PROBLEM
            again = ENDED if isinstance(error, SignInEnded) else TRY_AGAIN
            await store.failed(item.channel, said, again)
