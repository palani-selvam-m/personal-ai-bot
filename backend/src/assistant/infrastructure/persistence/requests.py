"""Bots, sharing choices, questions that wait for their owner, and the log."""

import json
from collections.abc import Iterable
from dataclasses import asdict
from datetime import datetime
from uuid import UUID

from assistant.application import tracing
from assistant.application.ports.live import SILENT, LivePort
from assistant.application.ports.requests import (
    BotRequest,
    Exchange,
    Line,
    Member,
    Profile,
    Status,
)
from assistant.domain.entities.leg import Leg
from assistant.domain.entities.timeline import Step
from assistant.domain.policies.access import (
    KEEP_ANSWER,
    KEEP_EXCHANGE,
    OWNER_TIME,
    RequestType,
    Sharing,
)
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.persistence.steps import read_steps, write_steps
from assistant.infrastructure.security.knowledge_keys import KnowledgeKeys

COLUMNS = (
    "id, requester, owner, topics, question, status, draft, note, answer, created_at, "
    "expires_at, trace, leg, origin, wanted, talk, notice"
)
TEXTS = ("question", "draft", "note", "answer", "wanted", "talk")
WAITING = "('drafting', 'pending')"
MAX_LOG = 30


class PostgresRequests:
    """People are given and returned by their ID.

    A question and its answer are encrypted with the key of the owner, who decides on them.
    """

    def __init__(
        self, database: Postgres, keys: KnowledgeKeys, live: LivePort = SILENT
    ) -> None:
        self._database = database
        self._keys = keys
        self._live = live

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

    async def profiles(self, owners: Iterable[str]) -> dict[str, Profile]:
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select a.* from agents a join app_users u on u.id = a.user_id "
                "where u.active and a.user_id = any($1::uuid[])",
                list(owners),
            )
        return {str(row["user_id"]): _profile(row) for row in rows}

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
        self._tell(owner)

    async def create(
        self,
        request_id: str,
        requester: str,
        owner: str,
        topics: list[RequestType],
        question: str,
        leg: Leg | None = None,
        origin: str = "",
        wanted: str = "",
        draft: str = "",
        until: datetime | None = None,
    ) -> tuple[BotRequest, bool]:
        async with self._database.system_connection() as db:
            row = await db.fetchrow(
                "insert into bot_requests (id, requester, owner, topics, question, expires_at, "
                "trace, leg, origin, wanted, draft, notice) values ($1, $2, $3, $4, $5, "
                "coalesce($8::timestamptz, now() + $6::interval), $7, $9, $10, $11, $12, $13) "
                f"on conflict do nothing returning {COLUMNS}",
                UUID(request_id),
                requester,
                owner,
                [t.value for t in topics],
                self._keys.of(owner).seal(question),
                OWNER_TIME,
                tracing.origin(),
                leg.expires_at if leg else until,
                UUID(leg.id) if leg else None,
                origin or None,
                self._keys.of(owner).seal(wanted),
                self._keys.of(owner).seal(draft),
                bool(leg and leg.notice),
            )
            new = row is not None
            if not new:
                row = await db.fetchrow(
                    f"select {COLUMNS} from bot_requests where id = $1", UUID(request_id)
                )
        if new:
            self._tell(owner)
        return self._request(row), new

    async def get(self, request_id: str) -> BotRequest | None:
        try:
            wanted = UUID(request_id)
        except ValueError:
            return None
        found = await self._read("id = $1", wanted)
        return found[0] if found else None

    async def extend(self, requester: str, request_id: str, until: datetime) -> None:
        async with self._database.system_connection() as db:
            owner = await db.fetchval(
                "update bot_requests set expires_at = $3 where id = $2 and requester = $1 "
                f"and status in {WAITING} and expires_at >= now() and expires_at <> $3 "
                "returning owner",
                requester,
                UUID(request_id),
                until,
            )
        if owner:
            self._tell(str(owner))

    async def waiting(self, owner: str) -> list[BotRequest]:
        return await self._read(f"owner = $1 and status in {WAITING} order by created_at", owner)

    async def drafting(self) -> list[BotRequest]:
        return await self._read("status = 'drafting' order by created_at")

    async def _read(self, condition: str, *values) -> list[BotRequest]:
        async with self._database.system_connection() as db:
            await db.execute(
                "update bot_requests set status = 'expired', question = '', draft = '', note = '', "
                "wanted = '', talk = '' "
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

    async def save_draft(self, request_id: str, draft: str, note: str, say: str = "") -> bool:
        request = await self.get(request_id)
        if not request:
            return False
        seal = self._keys.of(request.owner).seal
        talk = [*request.talk, *([Line("assistant", say)] if say else [])]
        return await self._change(
            request.owner,
            "update bot_requests set status = 'pending', draft = $2, note = $3, talk = $4 "
            "where id = $1 and status = 'drafting'",
            UUID(request_id),
            seal(draft),
            seal(note),
            seal(_written(talk)),
        )

    async def tell(
        self, owner: str, request_id: str, talk: list[Line], draft: str
    ) -> BotRequest | None:
        seal = self._keys.of(owner).seal
        changed = await self._change(
            owner,
            "update bot_requests set status = 'drafting', talk = $3, draft = $4, note = '' "
            "where id = $2 and owner = $1 and status = 'pending' and expires_at >= now()",
            owner,
            UUID(request_id),
            seal(_written(talk)),
            seal(draft),
        )
        return await self.get(request_id) if changed else None

    async def redraft(self, owner: str, request_id: str) -> BotRequest | None:
        changed = await self._change(
            owner,
            "update bot_requests set status = 'drafting', note = '' "
            "where id = $2 and owner = $1 and status = 'pending' and expires_at >= now()",
            owner,
            UUID(request_id),
        )
        return await self.get(request_id) if changed else None

    async def decide(self, owner: str, request_id: str, status: Status, answer: str) -> bool:
        return await self._change(
            owner,
            "update bot_requests set status = $3, answer = $4, question = '', draft = '', "
            "note = '', wanted = '', talk = '', decided_at = now() "
            f"where id = $2 and owner = $1 and status in {WAITING} and expires_at >= now()",
            owner,
            UUID(request_id),
            status,
            self._keys.of(owner).seal(answer),
        )

    async def withdraw(self, requester: str, request_id: str) -> None:
        async with self._database.system_connection() as db:
            owner = await db.fetchval(
                "update bot_requests set question = '', draft = '', note = '', answer = '', "
                "wanted = '', talk = '', "
                f"status = case when status in {WAITING} then 'withdrawn' else status end "
                "where id = $2 and requester = $1 returning owner",
                requester,
                UUID(request_id),
            )
            await db.execute(
                "delete from exchanges e using bot_requests r where e.id = r.id "
                "and r.id = $2 and r.requester = $1 and r.status = 'withdrawn'",
                requester,
                UUID(request_id),
            )
        if owner:
            self._tell(str(owner))

    async def save_exchange(self, owner: str, exchange: Exchange) -> None:
        seal = self._keys.of(owner).seal
        async with self._database.connection(owner) as db:
            await db.execute(
                "delete from exchanges where user_id = $1 and at < now() - $2::interval",
                owner,
                KEEP_EXCHANGE,
            )
            await db.execute(
                "insert into exchanges "
                "(id, user_id, requester, question, answer, note, origin, steps) "
                "values ($1, $2, $3, $4, $5, $6, $7, $8) "
                "on conflict (id) do update set answer = $5, note = $6, steps = $8",
                UUID(exchange.id),
                owner,
                exchange.requester,
                seal(exchange.question),
                seal(exchange.answer),
                seal(exchange.note),
                exchange.origin or None,
                seal(write_steps(exchange.steps)),
            )
        self._tell(owner)

    async def save_steps(self, owner: str, exchange_ids: list[str], steps: list[Step]) -> None:
        async with self._database.connection(owner) as db:
            await db.execute(
                "update exchanges set steps = $3 where user_id = $1 and id = any($2::uuid[])",
                owner,
                [UUID(i) for i in exchange_ids],
                self._keys.of(owner).seal(write_steps(steps)),
            )

    async def exchange(self, owner: str, exchange_id: str) -> Exchange | None:
        async with self._database.connection(owner) as db:
            row = await db.fetchrow(
                "select id, requester, question, answer, note, at, origin, steps from exchanges "
                "where user_id = $1 and id = $2 and at >= now() - $3::interval",
                owner,
                UUID(exchange_id),
                KEEP_EXCHANGE,
            )
        if not row:
            return None
        values = dict(row) | {name: str(row[name]) for name in ("id", "requester")}
        values["origin"] = str(row["origin"] or "")
        cipher = self._keys.of(owner)
        values |= {name: cipher.open(row[name]) for name in ("question", "answer", "note")}
        values["steps"] = read_steps(cipher.open(row["steps"]))
        return Exchange(**values)

    async def record(
        self,
        requester: str,
        owner: str,
        request: str,
        outcome: str,
        exchange: str,
        origin: str = "",
    ) -> None:
        async with self._database.system_connection() as db:
            await db.execute(
                "insert into access_log (requester, owner, request, outcome, exchange, origin) "
                "values ($1, $2, $3, $4, $5, $6)",
                requester,
                owner,
                str(request),
                str(outcome),
                UUID(exchange),
                origin or None,
            )
        self._tell(owner)

    async def log_about(self, owner: str) -> list[dict]:
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select id, at, requester, request, outcome, exchange, origin from access_log "
                "where owner = $1 "
                "order by id desc limit $2",
                owner,
                MAX_LOG,
            )
        return [
            {
                **row,
                "requester": str(row["requester"]),
                "exchange": str(row["exchange"] or ""),
                "origin": str(row["origin"] or ""),
            }
            for row in rows
        ]

    def _tell(self, owner: str) -> None:
        self._live.changed(owner, "requests")

    async def _change(self, tell: str, statement: str, *values) -> bool:
        """`tell` is whose pages show it."""
        async with self._database.system_connection() as db:
            done = await db.execute(statement, *values)
        changed = not done.endswith(" 0")
        if changed:
            self._tell(tell)
        return changed

    def _request(self, row) -> BotRequest:
        values = dict(row)
        values |= {name: str(values[name]) for name in ("id", "requester", "owner")}
        values |= {name: str(values[name] or "") for name in ("leg", "origin")}
        cipher = self._keys.of(values["owner"])
        values |= {t: cipher.open(values[t]) for t in TEXTS}
        values["talk"] = [Line(**line) for line in json.loads(values["talk"] or "[]")]
        values["topics"] = [RequestType(t) for t in values["topics"]]
        return BotRequest(**values)


def _written(talk: list[Line]) -> str:
    return json.dumps([asdict(line) for line in talk]) if talk else ""


def _profile(row) -> Profile:
    return Profile(
        bot_id=str(row["id"]),
        owner=str(row["user_id"]),
        name=row["name"],
        role=row["role"],
        projects=list(row["projects"]),
        updated_at=row["updated_at"],
    )
