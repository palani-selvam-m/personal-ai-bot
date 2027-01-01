from datetime import timedelta
from uuid import UUID

from assistant.domain.entities.rating import Example, Thumb
from assistant.domain.errors import DomainError
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.security.knowledge_keys import Cipher, KnowledgeKeys

KEEP = timedelta(days=365)
MOST_EXAMPLES = 200


class PostgresRatings:
    """What this user thinks of their answers. Every statement filters by user, the database checks
    that again, and texts are encrypted with a key of this user alone."""

    def __init__(self, database: Postgres, user_id: str, cipher: Cipher) -> None:
        self._database = database
        self._user_id = user_id
        self._cipher = cipher

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def rate(self, trace: str, rating: Thumb, tools: list[str]) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                # Another opinion takes the permission back: it was given for the first one.
                "insert into ratings (user_id, trace, conversation_id, rating, tools) values ($1, "
                "$2, (select m.conversation_id from messages m join conversations c "
                "on c.id = m.conversation_id where c.user_id = $1 and m.trace = $2 limit 1), "
                "$3, $4) on conflict (user_id, trace) do update set rating = excluded.rating, "
                "allowed = false, question = '', answer = '', note = '' "
                "where ratings.rating <> excluded.rating",
                self._user_id,
                trace,
                rating,
                tools,
            )

    async def allow(self, trace: str, note: str = "") -> None:
        async with self._database.connection(self._user_id) as db:
            # As they were saved, so that a page cannot put in anything else.
            answer = await db.fetchrow(
                "select m.id, m.conversation_id, m.content from messages m "
                "join conversations c on c.id = m.conversation_id "
                "where c.user_id = $1 and m.trace = $2 and m.role = 'assistant' limit 1",
                self._user_id,
                trace,
            )
            question = answer and await db.fetchval(
                "select content from messages where conversation_id = $1 and id < $2 "
                "and role = 'user' order by id desc limit 1",
                answer["conversation_id"],
                answer["id"],
            )
            if not question:
                raise DomainError("That answer is not saved, so it cannot become an example.")
            found = await db.fetchval(
                "update ratings set allowed = true, question = $3, answer = $4, note = $5, "
                "conversation_id = $6 where user_id = $1 and trace = $2 returning id",
                self._user_id,
                trace,
                question,
                answer["content"],
                self._cipher.seal(note.strip()),
                answer["conversation_id"],
            )
        if not found:
            raise DomainError("Rate the answer first.")

    async def take_back(self, trace: str) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update ratings set allowed = false, question = '', answer = '', note = '' "
                "where user_id = $1 and trace = $2",
                self._user_id,
                trace,
            )


class Examples:
    """Everyone's, but only those whose user agreed. For the developer, on the app's computer."""

    def __init__(self, database: Postgres, keys: KnowledgeKeys) -> None:
        self._database = database
        self._keys = keys

    async def all(self) -> list[Example]:
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select * from ratings where allowed order by created_at desc limit $1",
                MOST_EXAMPLES,
            )
        found = []
        for row in rows:
            cipher = self._keys.of(str(UUID(str(row["user_id"]))))
            question, answer, note = (cipher.open(row[c]) for c in ("question", "answer", "note"))
            found.append(Example(
                row["rating"], question, answer, note, list(row["tools"]), row["trace"],
                row["created_at"],
            ))  # fmt: skip
        return found
