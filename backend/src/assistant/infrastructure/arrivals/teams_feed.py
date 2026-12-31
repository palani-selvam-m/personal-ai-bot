"""New messages in one personal Teams account: one-to-one chats, and @mentions in groups."""

import time
from collections.abc import Callable
from datetime import datetime
from typing import Protocol
from urllib.parse import quote

from assistant.application.ports.arrivals import Begun, News
from assistant.domain.entities.arrival import Arrival
from assistant.domain.errors import DomainError
from assistant.domain.policies.arrivals import AT_ONCE, PREVIEW

EARLY = 120  # seconds before a token ends, it is no longer used
LIMITED = "Teams limits how often it may be asked just now. This is tried again by itself."


class Process(Protocol):
    usable: bool

    async def ask(self, do: str, **about) -> dict: ...


class Account(Protocol):
    """Where the sign-in is kept, and the only place that renews it."""

    @property
    def teams_signed_in(self) -> bool: ...

    async def teams_token(self) -> tuple[str, float]:
        """A token for a short time, and when it ends. May raise SignInEnded."""


class TeamsFeed:
    def __init__(
        self, user_id: str, account: Account, process: Process, lookup: Callable[[str], str]
    ) -> None:
        self._user_id = user_id
        self._account = account
        self._process = process
        self._lookup = lookup
        self._token = ("", 0.0)

    @property
    def connected(self) -> bool:
        return self._process.usable and self._account.teams_signed_in

    async def newest(self) -> int:
        """When the last message in any chat was written. One request."""
        return (await self._ask("newest"))["latest"]

    async def begin(self) -> Begun:
        self._token = ("", 0.0)  # it may be another account now
        found = await self._ask("begin")
        latest = found["latest"]
        # The second number: nothing before it is ever told.
        return Begun(f"{latest}:{latest + 1}", self._lookup(f"teams:{found['account']}"))

    async def since(self, cursor: str) -> News:
        since, floor = (int(part) for part in cursor.split(":"))
        found = await self._ask("look", since=since, floor=floor)
        new = [self._arrival(m) for m in found["messages"]]
        new = sorted(new, key=lambda a: a.at)
        if found["missed"] or len(new) > AT_ONCE:
            new = [_gap(found["latest"], new), *new[-AT_ONCE:]]
        return News(new, f"{found['latest']}:{floor}")

    async def end(self) -> None:
        self._token = ("", 0.0)
        if self._process.usable:
            await self._process.ask("forget", user=self._user_id)

    async def _ask(self, do: str, **about) -> dict:
        for again in (True, False):
            if self._token[1] - EARLY < time.time():
                self._token = await self._account.teams_token()
            reply = await self._process.ask(
                do, user=self._user_id, token=self._token[0], **about
            )
            if "found" in reply:
                return reply["found"]
            if reply["problem"] == "limited":
                raise DomainError(LIMITED)
            if reply["problem"] == "token" and again:
                self._token = ("", 0.0)
                continue
            break
        raise ConnectionError("Teams did not answer.")

    def _arrival(self, m: dict) -> Arrival:
        title = "Direct message"
        if m["kind"] == "mention":
            title = f"Mentioned you in {m['group'] or 'a group chat'}"
        return Arrival(
            channel="teams",
            # Sealed nowhere, so it must not show whose chat it is.
            external_id=self._lookup(f"teams:{m['chat']}/{m['id']}"),
            thread_id=m["chat"],
            kind=m["kind"],
            sender=(m["sender"] or "Someone")[:200],
            title=title[:PREVIEW],
            preview=(m["text"] or "(a picture or something else without text)")[:PREVIEW],
            link=_link(m["chat"], m["id"]),
            at=datetime.fromisoformat(m["time"]),
        )


def _link(chat: str, message: str) -> str:
    if not chat.startswith("19:"):
        return "https://teams.live.com/v2/"
    context = quote('{"contextType":"chat"}')
    return f"https://teams.live.com/l/message/{quote(chat)}/{quote(message)}?context={context}"


def _gap(latest: int, known: list[Arrival]) -> Arrival:
    at = known[0].at if known else datetime.fromtimestamp(latest / 1000).astimezone()
    return Arrival(
        "teams", f"gap-{latest}", "", "gap", "", "Some messages may be missing here",
        "Too much was new at once. Look into Teams yourself.", "", at,
    )  # fmt: skip


