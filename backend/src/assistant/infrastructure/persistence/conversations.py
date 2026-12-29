from datetime import timedelta
from uuid import UUID

from assistant.domain.entities.conversation import Conversation, SavedMessage
from assistant.domain.errors import DomainError
from assistant.infrastructure.persistence.database import Database

KEEP = timedelta(days=30)  # after the last message
MAX_LISTED = 50
MAX_TITLE = 80


class PostgresConversations:
    """Every statement filters by owner: this is what keeps users' chats apart."""

    def __init__(self, database: Database, owner: str) -> None:
        self._database = database
        self._owner = owner

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def all(self) -> list[Conversation]:
        async with self._database.connection() as db:
            await self._delete_old(db)
            rows = await db.fetch(
                "select id, title, updated_at from conversations where owner = $1 "
                "order by updated_at desc limit $2",
                self._owner,
                MAX_LISTED,
            )
        return [Conversation(str(row["id"]), row["title"], row["updated_at"]) for row in rows]

    async def messages(self, conversation_id: str) -> list[SavedMessage]:
        async with self._database.connection() as db:
            rows = await db.fetch(
                "select m.role, m.content, m.tools_used, m.warnings, m.actions, m.jobs "
                "from messages m "
                "join conversations c on c.id = m.conversation_id "
                "where c.owner = $1 and c.id = $2 order by m.id",
                self._owner,
                UUID(conversation_id),
            )
        if not rows:
            raise DomainError("That chat no longer exists.")
        return [
            SavedMessage(
                **{**dict(row), **{key: list(map(str, row[key])) for key in ("actions", "jobs")}}
            )
            for row in rows
        ]

    async def append(self, conversation_id: str, messages: list[SavedMessage]) -> None:
        title = " ".join(messages[0].content.split())
        if len(title) > MAX_TITLE:
            title = title[: MAX_TITLE - 1] + "…"
        async with self._database.connection() as db:
            await self._delete_old(db)
            found = await db.fetchval(
                "insert into conversations (id, owner, title) values ($1, $2, $3) "
                "on conflict (id) do update set updated_at = now() "
                "where conversations.owner = excluded.owner returning id",
                UUID(conversation_id),
                self._owner,
                title,
            )
            if not found:  # someone else's
                raise DomainError("That chat cannot be used.")
            await db.executemany(
                "insert into messages "
                "(conversation_id, role, content, tools_used, warnings, actions, jobs) "
                "values ($1, $2, $3, $4, $5, $6, $7)",
                [
                    (
                        found,
                        m.role,
                        m.content,
                        m.tools_used,
                        m.warnings,
                        list(map(UUID, m.actions)),
                        list(map(UUID, m.jobs)),
                    )
                    for m in messages
                ],
            )

    async def delete(self, conversation_id: str) -> None:
        async with self._database.connection() as db:
            await db.execute(
                "delete from conversations where owner = $1 and id = $2",
                self._owner,
                UUID(conversation_id),
            )

    async def _delete_old(self, db) -> None:
        await db.execute(
            "delete from conversations where owner = $1 and updated_at < now() - $2::interval",
            self._owner,
            KEEP,
        )
