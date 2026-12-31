from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from assistant.domain.entities.answer import Message
from assistant.domain.entities.note import Note


@dataclass(frozen=True)
class Unnoted:
    """What was said in a chat since its notes were written."""

    messages: list[Message]
    up_to: int  # number of the last of them


class NotePort(Protocol):
    """One user's notes about their chats."""

    @property
    def configured(self) -> bool: ...

    async def all(self) -> list[Note]:
        """Newest first."""
        ...

    async def closest(self, text: str) -> list[str]:
        """IDs of those closest in meaning. Empty if the model in use cannot compare texts."""
        ...

    async def waiting(self, but: str) -> list[str]:
        """This user's chats that have something new to note, without the one named."""
        ...

    async def claim(self, conversation_id: str) -> Unnoted | None:
        """None if there is nothing new, or somebody is at it already."""
        ...

    async def save(self, conversation_id: str, notes: Sequence[Note], up_to: int) -> bool:
        """Adds those without an ID and changes the others. True if more was said meanwhile."""
        ...


class QuietChats(Protocol):
    """Reaches everyone's chats, but only their IDs."""

    @property
    def configured(self) -> bool: ...

    async def quiet(self, after: timedelta) -> list[tuple[str, str]]:
        """User and chat, for those with something new to note and no message for this long."""
        ...
