from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from pydantic import TypeAdapter

from assistant.application.ports.jobs import ChatMessage
from assistant.domain.entities.job import (
    Ask,
    Details,
    Job,
    JobMessage,
    MessageState,
    Person,
    Schedule,
    Watch,
)
from assistant.domain.policies.jobs import VALID_FOR
from assistant.infrastructure.persistence.postgres import Postgres

MAX_LISTED = 40
KINDS = {"ask": TypeAdapter(Ask), "watch": TypeAdapter(Watch), "schedule": TypeAdapter(Schedule)}
COLUMNS = (
    "id, conversation_id, kind, title, details, status, progress, result, unseen, "
    "created_at, decided_at, finished_at"
)


def kind_of(details: Details) -> str:
    return type(details).__name__.lower()


class PostgresJobs:
    """Every statement filters by owner: this is what keeps users' jobs apart."""

    def __init__(self, database: Postgres, owner: str) -> None:
        self._database = database
        self._owner = owner

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def add(self, jobs: list[Job], conversation_id: str | None) -> list[Job]:
        async with self._database.connection() as db:
            return [
                _job(
                    await db.fetchrow(
                        "insert into jobs (owner, conversation_id, kind, title, details) "
                        f"values ($1, $2, $3, $4, $5) returning {COLUMNS}",
                        self._owner,
                        UUID(conversation_id) if conversation_id else None,
                        kind_of(job.details),
                        job.title,
                        _written(job.details),
                    )
                )
                for job in jobs
            ]

    async def recent(self) -> list[Job]:
        """Those still going on first, however old they are."""
        return await self._read(
            "true order by status = 'running' desc, position desc limit $2", MAX_LISTED
        )

    async def running(self) -> list[Job]:
        return await self._read("status = 'running' order by position")

    async def get(self, ids: list[str]) -> list[Job]:
        return await self._read("id = any($2::uuid[]) order by position", [UUID(i) for i in ids])

    async def _read(self, condition: str, *values) -> list[Job]:
        async with self._database.connection() as db:
            await db.execute(
                "update jobs set status = 'expired', finished_at = now() "
                "where owner = $1 and status = 'waiting' and created_at < now() - $2::interval",
                self._owner,
                VALID_FOR,
            )
            rows = await db.fetch(
                f"select {COLUMNS} from jobs where owner = $1 and {condition}",
                self._owner,
                *values,
            )
            messages = await db.fetch(
                "select job_id, chat_id, person, text, state, at, step, note from job_messages "
                "where job_id = any($1::uuid[]) order by at, id",
                [row["id"] for row in rows],
            )
        return [_job(row, (m for m in messages if m["job_id"] == row["id"])) for row in rows]

    async def claim(self, job: Job) -> bool:
        return await self._change(
            "update jobs set status = 'running', decided_at = now(), details = $3 "
            "where owner = $1 and id = $2 and status = 'waiting' "
            "and created_at >= now() - $4::interval",
            job.id,
            _written(job.details),
            VALID_FOR,
        )

    async def release(self, job_id: str) -> None:
        await self._change(
            "update jobs set status = 'waiting', decided_at = null "
            "where owner = $1 and id = $2 and status = 'running'",
            job_id,
        )

    async def close(self, job_id: str, status: str, result: str = "") -> bool:
        return await self._change(
            "update jobs set status = $3, result = case when $4 = '' then result else $4 end, "
            "progress = '', finished_at = now(), unseen = $3 in ('done', 'failed') "
            "where owner = $1 and id = $2 "
            "and status = case when $3 = 'dismissed' then 'waiting' else 'running' end",
            job_id,
            status,
            result,
        )

    async def note(self, job_id: str, progress: str) -> None:
        await self._change(
            "update jobs set progress = $3 where owner = $1 and id = $2 and status = 'running'",
            job_id,
            progress,
        )

    async def ran(self, job_id: str, result: str) -> None:
        await self._change(
            "update jobs set result = $3, unseen = true "
            "where owner = $1 and id = $2 and status = 'running'",
            job_id,
            result,
        )

    async def seen(self, ids: list[str]) -> None:
        async with self._database.connection() as db:
            await db.execute(
                "update jobs set unseen = false where owner = $1 and id = any($2::uuid[])",
                self._owner,
                [UUID(i) for i in ids],
            )

    async def claim_message(
        self, job_id: str, person: Person, step: int, text: str, at: datetime
    ) -> bool:
        return await self._change(
            "insert into job_messages (job_id, chat_id, person, step, text, state, at) "
            "select id, $3, $4, $5, $6, 'sending', $7 from jobs "
            "where owner = $1 and id = $2 and status = 'running' for share "
            "on conflict do nothing",
            job_id,
            person.chat_id,
            person.name,
            step,
            text,
            at,
        )

    async def settle_message(
        self, job_id: str, person: Person, step: int, state: MessageState, note: str = ""
    ) -> None:
        await self._change(
            "update job_messages m set state = $5, note = $6 from jobs j "
            "where j.id = m.job_id and j.owner = $1 and j.id = $2 "
            "and m.chat_id = $3 and m.step = $4 and m.state = 'sending'",
            job_id,
            person.chat_id,
            step,
            state,
            note,
        )

    async def add_replies(self, job_id: str, person: Person, replies: list[ChatMessage]) -> None:
        async with self._database.connection() as db:
            await db.executemany(
                "insert into job_messages "
                "(job_id, chat_id, person, text, state, received_id, at) "
                "select id, $3, $4, $5, 'received', $6, $7 from jobs "
                "where owner = $1 and id = $2 and status = 'running' "
                "on conflict do nothing",
                [
                    (self._owner, UUID(job_id), person.chat_id, person.name, r.text, r.id, r.at)
                    for r in replies
                ],
            )

    async def _change(self, statement: str, job_id: str, *values) -> bool:
        async with self._database.connection() as db:
            done = await db.execute(statement, self._owner, UUID(job_id), *values)
        return not done.endswith(" 0")


class PostgresJobRegistry:
    """Every user's running jobs, for the scheduler alone. It hands each to its owner's store."""

    def __init__(self, database: Postgres) -> None:
        self._database = database

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def running(self) -> list[Job]:
        async with self._database.connection() as db:
            rows = await db.fetch(
                f"select {COLUMNS} from jobs where status = 'running' order by position"
            )
        return [_job(row) for row in rows]

    async def owner(self, job_id: str) -> str | None:
        async with self._database.connection() as db:
            return await db.fetchval("select owner from jobs where id = $1", UUID(job_id))


def _written(details: Details) -> str:
    return KINDS[kind_of(details)].dump_json(details).decode()


def _job(row, messages: Iterable = ()) -> Job:
    values = dict(row)
    values["details"] = KINDS[values.pop("kind")].validate_json(values["details"])
    values["id"] = str(values["id"])
    values["conversation_id"] = str(values["conversation_id"] or "")
    job = Job(**values)
    kept = [JobMessage(**{k: v for k, v in dict(m).items() if k != "job_id"}) for m in messages]
    return replace(job, messages=kept)
