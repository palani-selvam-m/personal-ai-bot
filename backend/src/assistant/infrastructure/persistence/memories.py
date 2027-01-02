from collections.abc import Awaitable, Callable
from uuid import UUID

from assistant.application.ports.live import SILENT, LivePort
from assistant.domain.entities.memory import Memory, checked
from assistant.domain.errors import DomainError
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.security.knowledge_keys import Cipher

MAX_RULES = 30
CLOSEST = {"fact": 8, "playbook": 3}
COLUMNS = "id, user_id, kind, title, use_when, content, active, origin, created_at"

Embed = Callable[[str], Awaitable[list[float] | None]]


class PostgresMemories:
    """Every statement filters by user, the database checks that again, and the texts are
    encrypted with a key of this user alone."""

    def __init__(
        self,
        database: Postgres,
        user_id: str,
        embed: Embed,
        cipher: Cipher,
        live: LivePort = SILENT,
    ) -> None:
        self._database = database
        self._user_id = user_id
        self._embed = embed
        self._cipher = cipher
        self._live = live

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def recall(self, question: str) -> list[Memory]:
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                f"select {COLUMNS} from memories where user_id = $1 and active and kind = 'rule' "
                "order by updated_at desc limit $2",
                self._user_id,
                MAX_RULES,
            )
            counts = await db.fetch(
                "select kind, count(*) as total from memories "
                "where user_id = $1 and active and kind <> 'rule' group by kind",
                self._user_id,
            )
        # While everything fits there is nothing to choose, so no need for an embedding.
        choose = any(row["total"] > CLOSEST[row["kind"]] for row in counts)
        vector = await self._vector(question) if choose else None
        if vector is not None:
            await self._add_missing_vectors()
        async with self._database.connection(self._user_id) as db:
            for row in counts:
                rows += await db.fetch(
                    f"select {COLUMNS} from memories where user_id = $1 and active and kind = $2 "
                    "order by embedding <=> $3::text::vector, updated_at desc limit $4",
                    self._user_id,
                    row["kind"],
                    vector,
                    CLOSEST[row["kind"]],
                )
        return [self._memory(row) for row in rows]

    async def all(self) -> list[Memory]:
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                f"select {COLUMNS} from memories where user_id = $1 order by updated_at desc",
                self._user_id,
            )
        return [self._memory(row) for row in rows]

    async def add(self, memory: Memory) -> Memory:
        memory = checked(memory)
        vector = await self._vector_of(memory)
        async with self._database.connection(self._user_id) as db:
            row = await db.fetchrow(
                "insert into memories "
                "(user_id, kind, title, use_when, content, embedding, active, origin) "
                f"values ($1, $2, $3, $4, $5, $6::text::vector, $7, $8) returning {COLUMNS}",
                self._user_id,
                memory.kind,
                self._cipher.seal(memory.title),
                self._cipher.seal(memory.use_when),
                self._cipher.seal(memory.text),
                vector,
                memory.active,
                memory.origin,
            )
        self._live.changed(self._user_id, "memories")
        return self._memory(row)

    async def update(self, memory: Memory) -> Memory:
        memory = checked(memory)
        vector = await self._vector_of(memory)
        async with self._database.connection(self._user_id) as db:
            row = await db.fetchrow(
                "update memories set kind = $3, title = $4, use_when = $5, content = $6, "
                "embedding = $7::text::vector, updated_at = now() "
                f"where user_id = $1 and id = $2 returning {COLUMNS}",
                self._user_id,
                _uuid(memory.id),
                memory.kind,
                self._cipher.seal(memory.title),
                self._cipher.seal(memory.use_when),
                self._cipher.seal(memory.text),
                vector,
            )
        if not row:
            raise DomainError("This memory no longer exists.")
        self._live.changed(self._user_id, "memories")
        return self._memory(row)

    async def switch(self, memory_id: str, active: bool) -> None:
        async with self._database.connection(self._user_id) as db:
            found = await db.fetchval(
                "update memories set active = $3 where user_id = $1 and id = $2 returning id",
                self._user_id,
                _uuid(memory_id),
                active,
            )
        if not found:
            raise DomainError("This memory no longer exists.")
        self._live.changed(self._user_id, "memories")

    async def delete(self, memory_id: str) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "delete from memories where user_id = $1 and id = $2",
                self._user_id,
                _uuid(memory_id),
            )
        self._live.changed(self._user_id, "memories")

    def _memory(self, row) -> Memory:
        return Memory(
            kind=row["kind"],
            text=self._cipher.open(row["content"]),
            title=self._cipher.open(row["title"]),
            use_when=self._cipher.open(row["use_when"]),
            id=str(row["id"]),
            user_id=str(row["user_id"]),
            active=row["active"],
            origin=row["origin"],
            created_at=row["created_at"],
        )

    async def _vector_of(self, memory: Memory) -> str | None:
        if memory.kind == "rule":
            return None
        return await self._vector(memory.searched_by)

    async def _add_missing_vectors(self) -> None:
        """For what was saved while the model in use could not compare texts. Without one, it
        would come last and might never be recalled."""
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                f"select {COLUMNS} from memories "
                "where user_id = $1 and active and kind <> 'rule' and embedding is null",
                self._user_id,
            )
        for memory in map(self._memory, rows):
            vector = await self._vector(memory.searched_by)
            async with self._database.connection(self._user_id) as db:
                await db.execute(
                    "update memories set embedding = $3::text::vector "
                    "where user_id = $1 and id = $2 and embedding is null",
                    self._user_id,
                    _uuid(memory.id),
                    vector,
                )

    async def _vector(self, text: str) -> str | None:
        """None if the model in use cannot compare texts. Then the latest are recalled."""
        self._database.require()
        try:
            found = await self._embed(text)
            return None if found is None else str(found)
        except Exception as error:
            raise DomainError(f"The text could not be prepared for search: {error}") from error


def _uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as error:
        raise DomainError("That is not a valid ID.") from error
