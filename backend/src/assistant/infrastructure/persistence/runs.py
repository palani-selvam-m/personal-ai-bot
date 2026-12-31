from datetime import timedelta
from uuid import UUID

from assistant.domain.entities.run import Run
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.security.knowledge_keys import Cipher

KEEP = timedelta(days=1)  # one that was cut off, for its user to see


class PostgresRuns:
    """Questions being answered. Every statement filters by user, the database checks that again,
    and the question is encrypted with a key of this user alone."""

    def __init__(self, database: Postgres, user_id: str, cipher: Cipher) -> None:
        self._database = database
        self._user_id = user_id
        self._cipher = cipher

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def add(self, run: Run) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "insert into runs (id, user_id, conversation_id, question, created_at) "
                "values ($1, $2, $3, $4, $5) on conflict do nothing",
                UUID(run.id),
                self._user_id,
                UUID(run.conversation_id) if run.conversation_id else None,
                self._cipher.seal(run.question),
                run.created_at,
            )

    async def remove(self, run_id: str) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "delete from runs where user_id = $1 and id = $2", self._user_id, UUID(run_id)
            )

    async def left(self) -> list[Run]:
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                "select id, conversation_id, question, created_at from runs "
                "where user_id = $1 and created_at > now() - $2::interval order by created_at",
                self._user_id,
                KEEP,
            )
        return [
            Run(
                str(row["id"]),
                str(row["conversation_id"] or ""),
                self._cipher.open(row["question"]),
                row["created_at"],
            )
            for row in rows
        ]
