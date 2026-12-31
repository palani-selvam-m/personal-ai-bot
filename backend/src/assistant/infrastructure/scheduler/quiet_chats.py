"""Has notes written about chats that have gone quiet."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from assistant.application.ports.notes import QuietChats
from assistant.application.use_cases.keep_notes import KeepNotes

FIRST_AFTER = 2 * 60  # seconds after the start
EVERY = 5 * 60  # one small query for the whole app
log = logging.getLogger("assistant")


class NoteQuietChats:
    def __init__(
        self,
        chats: QuietChats,
        notes_of: Callable[[str], Awaitable[KeepNotes | None]],  # None: not for this user now
        after: timedelta,
    ) -> None:
        self._chats = chats
        self._notes_of = notes_of
        self._after = after
        self._task: asyncio.Task | None = None

    def open(self) -> None:
        if self._chats.configured:
            self._task = asyncio.create_task(self._always())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _always(self) -> None:
        await asyncio.sleep(FIRST_AFTER)
        while True:
            try:
                await self.round()
            except Exception as error:
                log.warning("Looking for quiet chats failed: %s", type(error).__name__)
            await asyncio.sleep(EVERY)

    async def round(self) -> None:
        """One after the other: nobody waits for them, and questions need the AI and database."""
        for user_id, conversation_id in await self._chats.quiet(self._after):
            try:
                if notes := await self._notes_of(user_id):
                    await notes.write(conversation_id)
            except Exception as error:  # the others get theirs all the same
                log.warning("Notes about a quiet chat: %s", type(error).__name__)
