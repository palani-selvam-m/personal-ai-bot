import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import timedelta
from uuid import UUID

from assistant.application.ports.live import SILENT, LivePort
from assistant.domain.entities.answer import Message, Source
from assistant.domain.entities.conversation import Conversation, SavedMessage
from assistant.domain.errors import DomainError
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.security.knowledge_keys import Cipher

KEEP = timedelta(days=30)  # after the last message
MAX_LISTED = 50
MAX_SAID = 200  # messages that can go along with a question, if they are short
MAX_TITLE = 80


def _title(text: str) -> str:
    title = " ".join(text.split())
    return title if len(title) <= MAX_TITLE else title[: MAX_TITLE - 1] + "…"


class PostgresConversations:
    """Every statement filters by user, the database checks that again, and the texts are
    encrypted with a key of this user alone."""

    def __init__(
        self,
        database: Postgres,
        user_id: str,
        cipher: Cipher,
        live: LivePort = SILENT,
        deleted: Callable[[], None] = lambda: None,  # called once a chat and its notes are gone
    ) -> None:
        self._database = database
        self._user_id = user_id
        self._cipher = cipher
        self._live = live
        self._deleted = deleted

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def all(self) -> list[Conversation]:
        async with self._database.connection(self._user_id) as db:
            await self._delete_old(db)
            rows = await db.fetch(
                "select id, title, updated_at from conversations where user_id = $1 "
                "order by updated_at desc limit $2",
                self._user_id,
                MAX_LISTED,
            )
        return [
            Conversation(str(row["id"]), self._cipher.open(row["title"]), row["updated_at"])
            for row in rows
        ]

    async def messages(self, conversation_id: str) -> list[SavedMessage]:
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                "select m.role, m.content, m.tools_used, m.warnings, m.actions, m.jobs, m.sources, "
                "m.changes, m.trace, coalesce(r.rating, '') as rating, "
                "coalesce(r.allowed, false) as example "
                "from messages m "
                "join conversations c on c.id = m.conversation_id "
                "left join ratings r on r.user_id = c.user_id and r.trace = m.trace "
                "and m.trace <> '' and m.role = 'assistant' "
                "where c.user_id = $1 and c.id = $2 order by m.id",
                self._user_id,
                UUID(conversation_id),
            )
        if not rows:
            raise DomainError("This chat no longer exists.")
        return [
            SavedMessage(
                role=row["role"],
                content=self._cipher.open(row["content"]),
                tools_used=row["tools_used"],
                warnings=[self._cipher.open(w) for w in row["warnings"]],
                actions=list(map(str, row["actions"])),
                jobs=list(map(str, row["jobs"])),
                sources=self._opened(row["sources"]),
                changes=list(map(str, row["changes"])),
                trace=row["trace"],
                rating=row["rating"],
                example=row["example"],
            )
            for row in rows
        ]

    async def said(self, conversation_id: str) -> list[Message]:
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                "select m.role, m.content from messages m "
                "join conversations c on c.id = m.conversation_id "
                "where c.user_id = $1 and c.id = $2 order by m.id desc limit $3",
                self._user_id,
                UUID(conversation_id),
                MAX_SAID,
            )
        return [Message(row["role"], self._cipher.open(row["content"])) for row in reversed(rows)]

    async def append(self, conversation_id: str, messages: list[SavedMessage]) -> None:
        title = _title(messages[0].content)
        async with self._database.connection(self._user_id) as db:
            await self._delete_old(db)
            found = await db.fetchval(
                "insert into conversations (id, user_id, title, unnoted) values ($1, $2, $3, true) "
                "on conflict (id) do update set updated_at = now(), unnoted = true, note_tries = 0 "
                "where conversations.user_id = excluded.user_id returning id",
                UUID(conversation_id),
                self._user_id,
                self._cipher.seal(title),
            )
            if not found:  # someone else's
                raise DomainError("That chat cannot be used.")
            await db.executemany(
                "insert into messages "
                "(conversation_id, role, content, tools_used, warnings, actions, jobs, sources, "
                "changes, trace) values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
                [
                    (
                        found,
                        m.role,
                        self._cipher.seal(m.content),
                        m.tools_used,
                        [self._cipher.seal(w) for w in m.warnings],
                        list(map(UUID, m.actions)),
                        list(map(UUID, m.jobs)),
                        self._sealed(m.sources),
                        list(map(UUID, m.changes)),
                        m.trace,
                    )
                    for m in messages
                ],
            )
        self._live.changed(self._user_id, "chats")

    async def rename(self, conversation_id: str, title: str) -> None:
        title = _title(title)
        if not title:
            raise DomainError("The title is empty.")
        async with self._database.connection(self._user_id) as db:
            # Its date stays: a new title is no new message, and keeps nothing longer.
            found = await db.fetchval(
                "update conversations set title = $3 where user_id = $1 and id = $2 returning id",
                self._user_id,
                UUID(conversation_id),
                self._cipher.seal(title),
            )
        if not found:
            raise DomainError("This chat no longer exists.")
        self._live.changed(self._user_id, "chats")

    async def delete(self, conversation_id: str) -> None:
        async with self._database.connection(self._user_id) as db:
            for table, column in (
                ("chat_notes", "conversation_id"),
                ("ratings", "conversation_id"),
                ("queued_questions", "conversation_id"),
                ("conversations", "id"),
            ):
                await db.execute(
                    f"delete from {table} where user_id = $1 and {column} = $2",
                    self._user_id,
                    UUID(conversation_id),
                )
        self._deleted()
        self._live.changed(self._user_id, "chats")

    def _sealed(self, sources: list[Source]) -> str:
        if not sources:
            return ""
        return self._cipher.seal(json.dumps([asdict(s) for s in sources]))

    def _opened(self, sealed: str) -> list[Source]:
        return [Source(**s) for s in json.loads(self._cipher.open(sealed) or "[]")]

    async def _delete_old(self, db) -> None:
        await db.execute(
            "delete from conversations where user_id = $1 and updated_at < now() - $2::interval",
            self._user_id,
            KEEP,
        )
