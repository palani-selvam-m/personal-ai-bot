"""Notes about what a chat was about, one for each matter, so that it can be picked up later.

They are written when a chat has become long, when it has gone quiet, and when the user begins
another one: always in the background, and only from what was said since the last time.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine, Sequence

from assistant.application import tracing
from assistant.application.ports.notes import NotePort
from assistant.domain.entities.answer import Message
from assistant.domain.entities.note import Note
from assistant.domain.errors import DomainError
from assistant.domain.policies.history import tokens
from assistant.domain.policies.notes import OFFERED, offered

MAX_ROUNDS = 5  # for one chat at a time; what is left waits for the next occasion
log = logging.getLogger("assistant")

# What is noted already, and what was said since, become the notes that are new or have changed.
Write = Callable[[list[Note], list[Message]], Awaitable[list[Note]]]


class KeepNotes:
    def __init__(
        self, store: NotePort, write: Write, limit: int, tracer: tracing.Tracer | None = None
    ) -> None:
        self._store = store
        self._write = write
        self._limit = limit  # tokens of a chat that go along with a question
        self._tracer = tracer or tracing.Tracer()
        self._tasks: set[asyncio.Task] = set()

    @property
    def configured(self) -> bool:
        return self._store.configured

    async def for_question(self, question: str, conversation_id: str) -> list[Note]:
        """Those of this chat, and those of others that the question could be about."""
        notes = await self._store.all()
        here = [n for n in notes if n.conversation_id == conversation_id]
        return [*here, *await self._offered([n for n in notes if n not in here], question)]

    async def _offered(self, notes: list[Note], text: str) -> list[Note]:
        if len(notes) <= OFFERED:  # nothing to choose, so nothing has to be compared
            return notes
        try:
            closest = await self._store.closest(text)
        except DomainError:
            closest = []  # they are still found by their words
        return offered(notes, text, closest)

    def after_answer(self, conversation_id: str, said: Sequence[str], began: bool) -> None:
        """`said`: the chat as far as it went along. Half of what fits is the time to begin, so
        that everything is noted before it no longer goes along."""
        if not self.configured:
            return
        if tokens(said) > self._limit // 2:
            self._start(self.write(conversation_id))
        if began:
            self._start(self._others(conversation_id))

    def _start(self, work: Coroutine) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)  # the event loop alone would not keep it alive
        task.add_done_callback(self._tasks.discard)

    async def _others(self, but: str) -> None:
        try:
            for conversation_id in await self._store.waiting(but):
                await self.write(conversation_id)
        except DomainError as error:
            log.warning("Chats without notes were not found: %s", tracing.kind_of(error))

    async def write(self, conversation_id: str) -> None:
        """Never fails: a chat whose notes could not be written is tried again later."""
        with self._tracer.trace(
            "notes", "chat", conversation_id=conversation_id, apart=True, quiet=True
        ) as running:
            try:
                for _ in range(MAX_ROUNDS):
                    if not await self._round(conversation_id):
                        break
            except Exception as error:
                running.fail(error)
                log.warning("Notes about a chat were not written: %s", tracing.kind_of(error))

    async def _round(self, conversation_id: str) -> bool:
        new = await self._store.claim(conversation_id)
        if new is None:
            return False
        notes = await self._store.all()
        here = [n for n in notes if n.conversation_id == conversation_id]
        said = "\n".join(m.content for m in new.messages if m.role == "user")
        # A matter that comes up again keeps its one note, also from an earlier chat.
        known = [*here, *await self._offered([n for n in notes if n not in here], said)]
        return await self._store.save(
            conversation_id, await self._write(known, new.messages), new.up_to
        )

    async def close(self) -> None:
        """What is cut off is written after the next start."""
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
