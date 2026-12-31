import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta
from uuid import UUID

from assistant.application.ports.notes import Unnoted
from assistant.domain.entities.answer import Message
from assistant.domain.entities.note import Note
from assistant.domain.errors import DomainError
from assistant.domain.policies.history import TOKEN
from assistant.domain.policies.notes import KEEP, OFFERED
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.security.knowledge_keys import Cipher

NOTE_NUMBERS = 512  # of an embedding, as in the table
MAX_NOTES = 300  # the newest of one user
REMEMBERED = 10 * 60  # seconds, so that not every question reads them all again
AT_ONCE = 100  # messages for one round of notes
LEASE = timedelta(minutes=10)
MAX_TRIES = 3  # until something new is said, because every attempt costs an AI call
OPEN = (
    f"unnoted and note_tries < {MAX_TRIES} and (note_after is null or note_after < now())"
)

Embed = Callable[[str], Awaitable[list[float] | None]]


class PostgresNotes:
    """Every statement filters by user, the database checks that again, and the texts are
    encrypted with a key of this user alone."""

    def __init__(
        self,
        database: Postgres,
        user_id: str,
        embed: Embed,
        cipher: Cipher,
        limit: int,  # tokens for one round of notes
        keep: timedelta = KEEP,
    ) -> None:
        self._database = database
        self._user_id = user_id
        self._embed = embed
        self._cipher = cipher
        self._limit = limit
        self._keep = keep
        self._read: tuple[float, list[Note]] | None = None

    @property
    def configured(self) -> bool:
        return self._database.configured

    def forget(self) -> None:
        """They have changed, so they are read again."""
        self._read = None

    async def all(self) -> list[Note]:
        if self._read and time.monotonic() - self._read[0] < REMEMBERED:
            return self._read[1]
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                "select id, user_id, conversation_id, title, content, updated_at from chat_notes "
                "where user_id = $1 and updated_at > now() - $2::interval "
                "order by updated_at desc limit $3",
                self._user_id,
                self._keep,
                MAX_NOTES,
            )
        notes = [
            Note(
                title=self._cipher.open(row["title"]),
                text=self._cipher.open(row["content"]),
                id=str(row["id"]),
                user_id=str(row["user_id"]),
                conversation_id=str(row["conversation_id"] or ""),
                updated_at=row["updated_at"],
            )
            for row in rows
        ]
        self._read = time.monotonic(), notes
        return notes

    async def closest(self, text: str) -> list[str]:
        vector = await self._vector(text)
        if vector is None:
            return []
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                "select id from chat_notes where user_id = $1 and embedding is not null "
                "order by embedding <=> $2::text::halfvec limit $3",
                self._user_id,
                vector,
                OFFERED,
            )
        return [str(row["id"]) for row in rows]

    async def waiting(self, but: str) -> list[str]:
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                f"select id from conversations where user_id = $1 and id <> $2 and {OPEN} "
                "order by updated_at desc limit 3",
                self._user_id,
                UUID(but),
            )
        return [str(row["id"]) for row in rows]

    async def claim(self, conversation_id: str) -> Unnoted | None:
        async with self._database.connection(self._user_id) as db:
            noted_to = await db.fetchval(
                "update conversations set note_after = now() + $3::interval, "
                f"note_tries = note_tries + 1 where user_id = $1 and id = $2 and {OPEN} "
                "returning noted_to",
                self._user_id,
                UUID(conversation_id),
                LEASE,
            )
            if noted_to is None:
                return None
            rows = await db.fetch(
                "select id, role, content from messages where conversation_id = $1 and id > $2 "
                "order by id limit $3",
                UUID(conversation_id),
                noted_to,
                AT_ONCE,
            )
        messages, length = [], 0
        for row in rows:
            text = self._cipher.open(row["content"])
            length += len(text)
            if messages and length > self._limit * TOKEN:
                break
            messages.append(Message(row["role"], text))
        if not messages:
            await self.save(conversation_id, [], noted_to)
            return None
        return Unnoted(messages, rows[len(messages) - 1]["id"])

    async def save(self, conversation_id: str, notes: Sequence[Note], up_to: int) -> bool:
        # Before a connection is taken: there are few, and this can take a while.
        vectors = [await self._quiet_vector(note) for note in notes]
        chat = UUID(conversation_id)
        async with self._database.connection(self._user_id) as db:
            # First of all, so that a message that is just being added is seen below.
            found = await db.fetchval(
                "select id from conversations where user_id = $1 and id = $2 for update",
                self._user_id,
                chat,
            )
            if not found:  # deleted meanwhile, so nothing of it is kept
                return False
            for note, vector in zip(notes, vectors, strict=True):
                values = (
                    self._user_id, chat, self._cipher.seal(note.title),
                    self._cipher.seal(note.text), vector,
                )  # fmt: skip
                if note.id:
                    await db.execute(
                        "update chat_notes set conversation_id = $2, title = $3, content = $4, "
                        "embedding = $5::text::halfvec, updated_at = now() "
                        "where user_id = $1 and id = $6",
                        *values,
                        UUID(note.id),
                    )
                else:
                    await db.execute(
                        "insert into chat_notes "
                        "(user_id, conversation_id, title, content, embedding) "
                        "values ($1, $2, $3, $4, $5::text::halfvec)",
                        *values,
                    )
            more = await db.fetchval(
                "update conversations set noted_to = $3, note_tries = 0, note_after = null, "
                "unnoted = exists (select 1 from messages where conversation_id = $2 and id > $3) "
                "where user_id = $1 and id = $2 returning unnoted",
                self._user_id,
                chat,
                up_to,
            )
            await db.execute(
                "delete from chat_notes where user_id = $1 and updated_at < now() - $2::interval",
                self._user_id,
                self._keep,
            )
        self.forget()
        return more

    async def _vector(self, text: str) -> str | None:
        try:
            found = await self._embed(text)
        except Exception as error:
            raise DomainError(f"The text could not be prepared for search: {error}") from error
        return None if found is None else str(found)

    async def _quiet_vector(self, note: Note) -> str | None:
        """Without one, a note is still found by its words."""
        try:
            return await self._vector(f"{note.title}\n{note.text}")
        except DomainError:
            return None


class PostgresQuietChats:
    """Which chats of anyone wait for their notes. Reads IDs and times only."""

    def __init__(self, database: Postgres) -> None:
        self._database = database

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def quiet(self, after: timedelta) -> list[tuple[str, str]]:
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                f"select user_id, id from conversations where {OPEN} "
                "and updated_at < now() - $1::interval order by updated_at limit 20",
                after,
            )
        return [(str(row["user_id"]), str(row["id"])) for row in rows]
