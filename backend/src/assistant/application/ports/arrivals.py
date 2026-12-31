"""New messages in someone's mail and chats: where they come from, and where they are kept."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from assistant.domain.entities.arrival import Arrival, Channel, Watch
from assistant.domain.errors import DomainError


class CursorLost(Exception):
    """The service no longer knows where we were, so what came since then cannot be told."""


class SignInEnded(DomainError):
    """Only the user can help: trying again soon would be of no use."""


@dataclass(frozen=True)
class Begun:
    cursor: str  # from now on
    lookup: str
    details: dict = field(default_factory=dict)


@dataclass(frozen=True)
class News:
    arrivals: Sequence[Arrival]
    cursor: str


class Feed(Protocol):
    """One account of one user."""

    @property
    def connected(self) -> bool: ...

    async def begin(self) -> Begun:
        """Asks the service to tell us of new messages, or to go on doing so."""

    async def since(self, cursor: str) -> News:
        """What is new and counts. May raise CursorLost."""

    async def end(self) -> None: ...


class ArrivalStore(Protocol):
    """The new messages and watches of one user."""

    @property
    def configured(self) -> bool: ...

    async def recent(self) -> list[Arrival]: ...

    async def unseen(self) -> int: ...

    async def seen(self, ids: Sequence[str]) -> None: ...

    async def watches(self) -> dict[Channel, Watch]: ...

    async def begun(self, channel: Channel, begun: Begun, afresh: bool) -> None:
        """`afresh`: from now, not from where it was."""

    async def keep(self, channel: Channel, news: News, look_again: timedelta) -> None:
        """The messages and how far we have read, both or neither."""

    async def failed(self, channel: Channel, problem: str, try_again: timedelta) -> None: ...

    async def turn(self, channel: Channel, on: bool) -> None: ...

    async def forget(self, channel: Channel) -> None:
        """The account is no longer connected: its messages go. That it was off stays."""


@dataclass(frozen=True)
class Due:
    user_id: str
    channel: Channel


class ArrivalRegistry(Protocol):
    """Over all users, but never what a message says."""

    async def users_of(self, channel: Channel, lookup: str) -> list[str]:
        """Whose account a notification is about: those who want to hear of it."""

    async def due(self, channels: Sequence[Channel], now: datetime) -> list[Due]:
        """Connected accounts that are not watched yet, or that have been quiet for a while."""

    async def watching(self, channel: Channel) -> list[str]:
        """Whose accounts are watched, and work."""

    async def postpone(self, due: Due, by: timedelta) -> None: ...
