"""The steps of questions on their way along the team chart."""

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from assistant.domain.entities.leg import OPEN, Leg
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.persistence.steps import read_steps, write_steps
from assistant.infrastructure.security.knowledge_keys import KnowledgeKeys

TEXTS = ("question", "wanted", "answer", "summary", "note")
COLUMNS = (
    "id, root, parent, requester, owner, about, direct, question, wanted, answer, summary, note, "
    "status, attempts, trace, expires_at, trail, notice, team"
)
KEEP = "interval '7 days'"  # after the end, for an asker whose job never came for it


class PostgresLegs:
    """The texts of each step are encrypted with the key of the person asked."""

    def __init__(self, database: Postgres, keys: KnowledgeKeys) -> None:
        self._database = database
        self._keys = keys

    async def get(self, leg_id: str) -> Leg | None:
        found = await self._read("id = $1", leg_id)
        return found[0] if found else None

    async def tree(self, root: str) -> list[Leg]:
        return await self._read("root = $1 order by created_at, id", root)

    async def _read(self, condition: str, wanted: str) -> list[Leg]:
        try:
            number = UUID(wanted)
        except ValueError:
            return []
        async with self._database.system_connection() as db:
            rows = await db.fetch(f"select {COLUMNS} from chain_legs where {condition}", number)
        return [self._leg(row) for row in rows]

    async def begin(self, root: Leg) -> None:
        async with self._database.system_connection() as db:
            await db.execute(f"delete from chain_legs where expires_at < now() - {KEEP}")
            await self._insert(db, [root])

    async def save(self, leg: Leg, children: Iterable[Leg] = ()) -> bool:
        """Together, so that a step is never passed on without its next ones, or twice."""
        seal = self._keys.of(leg.owner).seal
        async with self._database.system_connection() as db, db.transaction():
            done = await db.execute(
                "update chain_legs set status = $2, answer = $3, summary = $4, note = $5, "
                "attempts = $6, wanted = $8, trail = $9 where id = $1 and status = any($7::text[])",
                UUID(leg.id),
                leg.status,
                seal(leg.answer),
                seal(leg.summary),
                seal(leg.note),
                leg.attempts,
                list(OPEN),
                seal(leg.wanted),
                seal(write_steps(leg.trail)),
            )
            if done.endswith(" 0"):
                return False
            await self._insert(db, children)
        return True

    async def extend(self, root: str, until: datetime) -> None:
        async with self._database.system_connection() as db:
            await db.execute(
                "update chain_legs set expires_at = $2 "
                "where root = $1 and status = any($3::text[])",
                UUID(root),
                until,
                list(OPEN),
            )

    async def forget(self, root: str) -> None:
        async with self._database.system_connection() as db:
            await db.execute("delete from chain_legs where id = $1 and parent is null", UUID(root))

    async def _insert(self, db, legs: Iterable[Leg]) -> None:
        for leg in legs:
            seal = self._keys.of(leg.owner).seal
            await db.execute(
                "insert into chain_legs (id, root, parent, requester, owner, about, direct, "
                "question, wanted, note, status, trace, expires_at, notice, team) "
                "values ($1, $2, $3, $4, $5, $6::uuid[], $7, $8, $9, $10, $11, $12, $13, $14, $15) "
                "on conflict do nothing",
                UUID(leg.id),
                UUID(leg.root),
                UUID(leg.parent) if leg.parent else None,
                leg.requester,
                leg.owner,
                leg.about,
                leg.direct,
                seal(leg.question),
                seal(leg.wanted),
                seal(leg.note),
                leg.status,
                leg.trace,
                leg.expires_at,
                leg.notice,
                leg.team,
            )

    def _leg(self, row) -> Leg:
        values = dict(row)
        values |= {n: str(values[n]) for n in ("id", "root", "requester", "owner")}
        values |= {"parent": str(values["parent"] or ""), "about": [str(a) for a in row["about"]]}
        cipher = self._keys.of(values["owner"])
        values["trail"] = read_steps(cipher.open(values["trail"]))
        return Leg(**values | {name: cipher.open(values[name]) for name in TEXTS})
