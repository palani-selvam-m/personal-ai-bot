"""Stops bots from answering each other when that keeps failing, like a fuse, or by hand.

Each attempt costs AI calls, and one question to a team is many attempts: if the AI or a source is
away, they would all fail one after the other. While it is stopped nothing is lost: a question goes
to its person on a card, only without an answer prepared. What people ask their own bot goes on.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

FAILURES = 5  # in a row, whoever's bots they were
WITHIN = timedelta(minutes=15)  # older ones no longer count
PAUSE = timedelta(minutes=10)  # then one is tried, and a failure stops it again
STOPPED = "Assistants do not answer each other at the moment, so the question goes to the person."
log = logging.getLogger("assistant")


@dataclass(frozen=True)
class State:
    """For the page. Never who failed or why: only how many and until when."""

    paused: bool = False
    by_hand: bool = False
    until: datetime | None = None  # of a stop that ends by itself
    failures: int = 0  # in a row


class Switch(Protocol):
    """Where a stop by hand is kept, so that a restart does not undo it."""

    def load(self, name: str) -> dict | None: ...

    def save(self, name: str, value: dict) -> None: ...

    def delete(self, name: str) -> None: ...


class Breaker:
    KEY = "bots_paused"

    def __init__(
        self,
        switch: Switch | None = None,
        tell: Callable[[], None] = lambda: None,  # everyone's open pages
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._switch = switch
        self._tell = tell
        self._now = now
        self._failed: list[datetime] = []
        self._until: datetime | None = None
        self._trying = False  # one attempt after a stop, before the others may go on
        self._lock = threading.Lock()

    def stopped_by_hand(self) -> bool:
        """May wait for the database: call it in a thread."""
        try:
            return bool(self._switch and self._switch.load(self.KEY))
        except Exception as error:
            log.warning("Whether bots are stopped is not known: %s", type(error).__name__)
            return False

    def may_try(self) -> bool:
        with self._lock:
            if self._until is None:
                return True
            if self._now() < self._until or self._trying:
                return False
            self._trying = True
            return True

    def worked(self) -> None:
        with self._lock:
            was, self._until, self._failed, self._trying = self._until, None, [], False
        if was:
            log.info("Bots answer each other again.")
            self._tell()

    def failed(self) -> None:
        with self._lock:
            now = self._now()
            self._failed = [at for at in self._failed if now - at < WITHIN] + [now]
            again = self._trying
            if not again and (self._until or len(self._failed) < FAILURES):
                return  # those that began before the stop end after it, and prolong nothing
            self._until, self._trying = now + PAUSE, False
        log.warning("Bots stopped answering each other after %d failures.", len(self._failed))
        self._tell()

    def gave_up(self) -> None:
        """The attempt was stopped before it could show anything."""
        with self._lock:
            self._trying = False

    def state(self) -> State:
        """May wait for the database: call it in a thread."""
        by_hand = self.stopped_by_hand()
        with self._lock:
            until = self._until if self._until and self._until > self._now() else None
            return State(by_hand or until is not None, by_hand, until, len(self._failed))

    def stop(self) -> None:
        if self._switch:
            self._switch.save(self.KEY, {"at": self._now().isoformat()})
        self._tell()

    def go_on(self) -> None:
        if self._switch:
            self._switch.delete(self.KEY)
        with self._lock:
            self._until, self._failed, self._trying = None, [], False
        self._tell()
