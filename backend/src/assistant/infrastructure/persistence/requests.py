"""Bots, sharing choices, questions that wait for their owner, and the log."""

from collections.abc import Iterable
from uuid import UUID

from assistant.application.ports.requests import BotRequest, Member, Profile, Status
from assistant.domain.policies.access import KEEP_ANSWER, OWNER_TIME, RequestType, Sharing
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.security.knowledge_keys import KnowledgeKeys

COLUMNS = (
    "id, requester, owner, topics, question, status, draft, note, answer, created_at, expires_at"
)
WAITING = "('drafting', 'pending')"
MAX_LOG = 30


class PostgresRequests:
    """People are given and returned by their ID, except where it says email.

    A question and its answer are encrypted with the key of the owner, who decides on them.
    """

    def __init__(self, database: Postgres, keys: KnowledgeKeys) -> None:
        self._database = database
        self._keys = keys

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def save_profile(
        self, owner: str, name: str, role: str, projects: list[str] | None
    ) -> Profile:
        async with self._database.system_connection() as db:
            row = await db.fetchrow(
                "insert into agents (user_id, name, role, projects) "
                "values ($1, $2, $3, coalesce($4, '{}'::text[])) "
                "on conflict (user_id) do update set name = $2, role = $3, "
                "projects = coalesce($4, agents.projects), updated_at = now() "
                "returning *",
                owner,
                name,
                role,
                projects,
            )
        return _profile(row)

    async def profile(self, owner: str) -> Profile | None:
        async with self._database.system_connection() as db:
            row = await db.fetchrow("select * from agents where user_id = $1", owner)
        return _profile(row) if row else None

    async def people(self, owners: Iterable[str]) -> dict[str, Member]:
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select id, erp_user, name from app_users where id = any($1::uuid[])",
                list(owners),
            )
        return {str(r["id"]): Member(r["erp_user"] or "", r["name"]) for r in rows}

    async def profiles(self, emails: Iterable[str]) -> dict[str, Profile]:
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select a.*, u.erp_user from agents a join app_users u on u.id = a.user_id "
                "where u.active and u.erp_user = any($1::text[])",
                list(emails),
            )
        return {row["erp_user"]: _profile(row) for row in rows}

    async def profile_of(self, bot_id: str) -> Profile | None:
        try:
            wanted = UUID(bot_id)
        except ValueError:
            return None
        async with self._database.system_connection() as db:
            row = await db.fetchrow(
                "select a.* from agents a join app_users u on u.id = a.user_id "
                "where u.active and a.id = $1",
                wanted,
            )
        return _profile(row) if row else None

    async def sharing(self, owner: str) -> dict[RequestType, Sharing]:
        async with self._database.system_connection() as db:
            rows = await db.fetch("select request, choice from sharing where user_id = $1", owner)
        return {RequestType(row["request"]): Sharing(row["choice"]) for row in rows}

    async def save_sharing(self, owner: str, request: RequestType, choice: Sharing) -> None:
        async with self._database.system_connection() as db:
            await db.execute(
                "insert into sharing (user_id, request, choice) values ($1, $2, $3) "
                "on conflict (user_id, request) do update set choice = $3",
                owner,
                request.value,
                choice.value,
            )

    async def create(
        self, request_id: str, requester: str, owner: str, topics: list[RequestType], question: str
    ) -> tuple[BotRequest, bool]:
        async with self._database.system_connection() as db:
            row = await db.fetchrow(
                "insert into bot_requests (id, requester, owner, topics, question, expires_at) "
                "values ($1, $2, $3, $4, $5, now() + $6::interval) "
                f"on conflict do nothing returning {COLUMNS}",
                UUID(request_id),
                requester,
                owner,
                [t.value for t in topics],
                self._keys.of(owner).seal(question),
                OWNER_TIME,
            )
            if row:
                return self._request(row), True
            row = await db.fetchrow(
                f"select {COLUMNS} from bot_requests where id = $1", UUID(request_id)
            )
        return self._request(row), False

    async def get(self, request_id: str) -> BotRequest | None:
        try:
            wanted = UUID(request_id)
        except ValueError:
            return None
        found = await self._read("id = $1", wanted)
        return found[0] if found else None

    async def waiting(self, owner: str) -> list[BotRequest]:
        return await self._read(f"owner = $1 and status in {WAITING} order by created_at", owner)

    async def drafting(self) -> list[BotRequest]:
        return await self._read("status = 'drafting' order by created_at")

    async def _read(self, condition: str, *values) -> list[BotRequest]:
        async with self._database.system_connection() as db:
            await db.execute(
                "update bot_requests set status = 'expired', question = '', draft = '', note = '' "
                f"where status in {WAITING} and expires_at < now()"
            )
            await db.execute(
                "update bot_requests set answer = '' "
                "where answer <> '' and decided_at < now() - $1::interval",
                KEEP_ANSWER,
            )
            rows = await db.fetch(
                f"select {COLUMNS} from bot_requests where {condition}", *values
            )
        return [self._request(row) for row in rows]

    async def save_draft(self, request_id: str, draft: str, note: str) -> bool:
        request = await self.get(request_id)
        if not request:
            return False
        seal = self._keys.of(request.owner).seal
        return await self._change(
            "update bot_requests set status = 'pending', draft = $2, note = $3 "
            "where id = $1 and status = 'drafting'",
            UUID(request_id),
            seal(draft),
            seal(note),
        )

    async def decide(self, owner: str, request_id: str, status: Status, answer: str) -> bool:
        return await self._change(
            "update bot_requests set status = $3, answer = $4, question = '', draft = '', "
            "note = '', decided_at = now() "
            f"where id = $2 and owner = $1 and status in {WAITING} and expires_at >= now()",
            owner,
            UUID(request_id),
            status,
            self._keys.of(owner).seal(answer),
        )

    async def withdraw(self, requester: str, request_id: str) -> None:
        await self._change(
            "update bot_requests set question = '', draft = '', note = '', answer = '', "
            f"status = case when status in {WAITING} then 'withdrawn' else status end "
            "where id = $2 and requester = $1",
            requester,
            UUID(request_id),
        )

    async def record(self, requester: str, owner: str, request: str, outcome: str) -> None:
        async with self._database.system_connection() as db:
            await db.execute(
                "insert into access_log (requester, owner, request, outcome) "
                "values ($1, $2, $3, $4)",
                requester,
                owner,
                str(request),
                str(outcome),
            )

    async def log_about(self, owner: str) -> list[dict]:
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select at, requester, request, outcome from access_log where owner = $1 "
                "order by id desc limit $2",
                owner,
                MAX_LOG,
            )
        return [{**row, "requester": str(row["requester"])} for row in rows]

    async def _change(self, statement: str, *values) -> bool:
        async with self._database.system_connection() as db:
            done = await db.execute(statement, *values)
        return not done.endswith(" 0")

    def _request(self, row) -> BotRequest:
        values = dict(row)
        values |= {name: str(values[name]) for name in ("id", "requester", "owner")}
        cipher = self._keys.of(values["owner"])
        values |= {t: cipher.open(values[t]) for t in ("question", "draft", "note", "answer")}
        values["topics"] = [RequestType(t) for t in values["topics"]]
        return BotRequest(**values)


def _profile(row) -> Profile:
    return Profile(
        bot_id=str(row["id"]),
        owner=str(row["user_id"]),
        name=row["name"],
        role=row["role"],
        projects=list(row["projects"]),
        updated_at=row["updated_at"],
    )
