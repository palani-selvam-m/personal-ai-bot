from datetime import timedelta
from uuid import UUID

from assistant.application.ports.live import SILENT, LivePort
from assistant.domain.entities.run import Queued
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.security.knowledge_keys import Cipher

KEEP = timedelta(days=30)  # as long as the chat it was written in
MINE = "user_id = $1 and conversation_id = $2"


class PostgresQueue:
    """Questions that wait for their turn. Every statement filters by user, the database checks that
    again, and the question is encrypted with a key of this user alone."""

    def __init__(
        self, database: Postgres, user_id: str, cipher: Cipher, live: LivePort = SILENT
    ) -> None:
        self._database = database
        self._user_id = user_id
        self._cipher = cipher
        self._live = live

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def waiting(self, conversation_id: str) -> list[Queued]:
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                "select id, question, mentions from queued_questions "
                f"where {MINE} order by place",
                self._user_id,
                UUID(conversation_id),
            )
        return [
            Queued(
                str(row["id"]),
                conversation_id,
                self._cipher.open(row["question"]),
                tuple(map(str, row["mentions"])),
            )
            for row in rows
        ]

    async def add(self, queued: Queued) -> None:
        await self._change(
            "insert into queued_questions (user_id, conversation_id, id, question, mentions) "
            "values ($1, $2, $3, $4, $5) on conflict do nothing",
            queued.conversation_id,
            queued.id,
            self._cipher.seal(queued.question),
            list(map(UUID, queued.mentions)),
        )

    async def reword(self, queued: Queued) -> bool:
        return await self._change(
            f"update queued_questions set question = $4, mentions = $5 where {MINE} and id = $3",
            queued.conversation_id,
            queued.id,
            self._cipher.seal(queued.question),
            list(map(UUID, queued.mentions)),
        )

    async def remove(self, conversation_id: str, queued_id: str) -> bool:
        return await self._change(
            f"delete from queued_questions where {MINE} and id = $3", conversation_id, queued_id
        )

    async def put_first(self, conversation_id: str, queued_id: str) -> bool:
        return await self._change(
            "update queued_questions set place = "
            f"(select min(place) - 1 from queued_questions where {MINE}) where {MINE} and id = $3",
            conversation_id,
            queued_id,
        )

    async def take(self, conversation_id: str, queued_id: str) -> bool:
        async with self._database.connection(self._user_id) as db:  # one transaction
            moved = await db.fetchval(
                f"with taken as (delete from queued_questions where {MINE} and id = $3 "
                "returning id, user_id, conversation_id, question) "
                "insert into runs (id, user_id, conversation_id, question) "
                "select id, user_id, conversation_id, question from taken returning id",
                self._user_id,
                UUID(conversation_id),
                UUID(queued_id),
            )
            if moved:  # the chat goes on, so one that a restart cut off before is history
                await db.execute(
                    f"delete from runs where {MINE} and id <> $3",
                    self._user_id,
                    UUID(conversation_id),
                    moved,
                )
        if moved:
            self._live.changed(self._user_id, "queue")
        return bool(moved)

    async def _change(self, statement: str, conversation_id: str, queued_id: str, *more) -> bool:
        async with self._database.connection(self._user_id) as db:
            done = await db.execute(
                statement, self._user_id, UUID(conversation_id), UUID(queued_id), *more
            )
        changed = not done.endswith(" 0")
        if changed:
            self._live.changed(self._user_id, "queue")
        return changed
