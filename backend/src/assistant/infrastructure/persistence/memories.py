from collections.abc import Awaitable, Callable
from dataclasses import replace
from uuid import UUID

from assistant.domain.entities.memory import Memory, checked
from assistant.domain.errors import DomainError
from assistant.infrastructure.persistence.postgres import Postgres

MAX_RULES = 30
CLOSEST = {"fact": 8, "playbook": 3}
COLUMNS = "id, kind, title, use_when, content"

Embed = Callable[[str], Awaitable[list[float]]]


class PostgresMemories:
    """Every statement filters by owner: this is what keeps users' memories apart."""

    def __init__(self, database: Postgres, owner: str, embed: Embed) -> None:
        self._database = database
        self._owner = owner
        self._embed = embed

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def recall(self, question: str) -> list[Memory]:
        async with self._database.connection() as db:
            rows = await db.fetch(
                f"select {COLUMNS} from memories where owner = $1 and kind = 'rule' "
                "order by updated_at desc limit $2",
                self._owner,
                MAX_RULES,
            )
            counts = await db.fetch(
                "select kind, count(*) as total from memories "
                "where owner = $1 and kind <> 'rule' group by kind",
                self._owner,
            )
        # While everything fits there is nothing to choose, so no need for an embedding.
        choose = any(row["total"] > CLOSEST[row["kind"]] for row in counts)
        vector = await self._vector(question) if choose else None
        async with self._database.connection() as db:
            for row in counts:
                rows += await db.fetch(
                    f"select {COLUMNS} from memories where owner = $1 and kind = $2 "
                    "order by embedding <=> $3::text::vector, updated_at desc limit $4",
                    self._owner,
                    row["kind"],
                    vector,
                    CLOSEST[row["kind"]],
                )
        return [_memory(row) for row in rows]

    async def all(self) -> list[Memory]:
        async with self._database.connection() as db:
            rows = await db.fetch(
                f"select {COLUMNS} from memories where owner = $1 order by updated_at desc",
                self._owner,
            )
        return [_memory(row) for row in rows]

    async def add(self, memory: Memory) -> Memory:
        memory = checked(memory)
        vector = await self._vector_of(memory)
        async with self._database.connection() as db:
            new_id = await db.fetchval(
                "insert into memories (owner, kind, title, use_when, content, embedding) "
                "values ($1, $2, $3, $4, $5, $6::text::vector) returning id",
                self._owner,
                memory.kind,
                memory.title,
                memory.use_when,
                memory.text,
                vector,
            )
        return replace(memory, id=str(new_id))

    async def update(self, memory: Memory) -> Memory:
        memory = checked(memory)
        vector = await self._vector_of(memory)
        async with self._database.connection() as db:
            found = await db.fetchval(
                "update memories set kind = $3, title = $4, use_when = $5, content = $6, "
                "embedding = $7::text::vector, updated_at = now() "
                "where owner = $1 and id = $2 returning id",
                self._owner,
                _uuid(memory.id),
                memory.kind,
                memory.title,
                memory.use_when,
                memory.text,
                vector,
            )
        if not found:
            raise DomainError("That memory no longer exists.")
        return memory

    async def delete(self, memory_id: str) -> None:
        async with self._database.connection() as db:
            await db.execute(
                "delete from memories where owner = $1 and id = $2", self._owner, _uuid(memory_id)
            )

    async def _vector_of(self, memory: Memory) -> str | None:
        return None if memory.kind == "rule" else await self._vector(memory.searched_by)

    async def _vector(self, text: str) -> str:
        self._database.require()
        try:
            return str(await self._embed(text))
        except Exception as error:
            raise DomainError(f"The text could not be prepared for search: {error}") from error


def _uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as error:
        raise DomainError("That is not a valid ID.") from error


def _memory(row) -> Memory:
    return Memory(
        kind=row["kind"],
        text=row["content"],
        title=row["title"],
        use_when=row["use_when"],
        id=str(row["id"]),
    )
