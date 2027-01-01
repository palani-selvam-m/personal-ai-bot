import logging
from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID

from pydantic import TypeAdapter

from assistant.application import tracing
from assistant.application.ports.jobs import ChatMessage
from assistant.application.ports.live import SILENT, LivePort
from assistant.domain.entities.job import (
    Ask,
    Chain,
    Colleague,
    Details,
    Job,
    JobMessage,
    MessageState,
    Notice,
    Person,
    Poll,
    Schedule,
    Watch,
)
from assistant.domain.entities.timeline import Step
from assistant.domain.errors import DomainError
from assistant.domain.policies.jobs import VALID_FOR
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.persistence.steps import read_steps, write_steps
from assistant.infrastructure.security.knowledge_keys import Cipher, KnowledgeKeys

MAX_LISTED = 40
WORTH_TELLING = timedelta(minutes=5)  # shorter waits would have the pages read every minute
KINDS = {
    kind.__name__.lower(): TypeAdapter(kind)
    for kind in (Ask, Watch, Schedule, Colleague, Chain, Poll, Notice)
}
COLUMNS = (
    "id, conversation_id, kind, title, details, status, progress, result, unseen, "
    "created_at, decided_at, finished_at, checked_at, next_at, trace, steps, "
    "told, misses, looked_at"
)


def kind_of(details: Details) -> str:
    return type(details).__name__.lower()


class PostgresJobs:
    """Every statement filters by user, the database checks that again, and the texts are
    encrypted with a key of this user alone."""

    def __init__(
        self, database: Postgres, user_id: str, cipher: Cipher, live: LivePort = SILENT
    ) -> None:
        self._database = database
        self._user_id = user_id
        self._cipher = cipher
        self._live = live
        self._noted: dict[str, str] = {}  # what the pages know of those that are running

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def add(self, jobs: list[Job], conversation_id: str | None) -> list[Job]:
        async with self._database.connection(self._user_id) as db:
            added = [
                _job(
                    await db.fetchrow(
                        "insert into jobs (user_id, conversation_id, kind, title, details, trace) "
                        f"values ($1, $2, $3, $4, $5, $6) returning {COLUMNS}",
                        self._user_id,
                        UUID(conversation_id) if conversation_id else None,
                        kind_of(job.details),
                        self._cipher.seal(job.title),
                        self._written(job.details),
                        tracing.origin(),
                    ),
                    self._cipher,
                )
                for job in jobs
            ]
        self._tell()
        return added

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
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update jobs set status = 'expired', finished_at = now() "
                "where user_id = $1 and status = 'waiting' and created_at < now() - $2::interval",
                self._user_id,
                VALID_FOR,
            )
            rows = await db.fetch(
                f"select {COLUMNS} from jobs where user_id = $1 and {condition}",
                self._user_id,
                *values,
            )
            messages = await db.fetch(
                "select job_id, chat_id, person, text, state, at, step, note from job_messages "
                "where job_id = any($1::uuid[]) order by at, id",
                [row["id"] for row in rows],
            )
        return [
            _job(row, self._cipher, (m for m in messages if m["job_id"] == row["id"]))
            for row in rows
        ]

    async def claim(self, job: Job) -> bool:
        return await self._change(
            "update jobs set status = 'running', decided_at = now(), details = $3 "
            "where user_id = $1 and id = $2 and status = 'waiting' "
            "and created_at >= now() - $4::interval",
            job.id,
            self._written(job.details),
            VALID_FOR,
        )

    async def change(self, job_id: str, details: Details) -> bool:
        return await self._change(
            "update jobs set details = $3 where user_id = $1 and id = $2 and status = 'running'",
            job_id,
            self._written(details),
        )

    async def release(self, job_id: str) -> None:
        await self._change(
            "update jobs set status = 'waiting', decided_at = null "
            "where user_id = $1 and id = $2 and status = 'running'",
            job_id,
        )

    async def close(self, job_id: str, status: str, result: str = "") -> bool:
        self._noted.pop(job_id, None)
        return await self._change(
            "update jobs set status = $3, result = case when $4 = '' then result else $4 end, "
            "progress = '', finished_at = now(), next_at = null, unseen = $3 in ('done', 'failed') "
            "where user_id = $1 and id = $2 "
            "and status = case when $3 = 'dismissed' then 'waiting' else 'running' end",
            job_id,
            status,
            self._cipher.seal(result),
        )

    async def note(self, job_id: str, progress: str) -> None:
        done = await self._change(
            "update jobs set progress = $3 where user_id = $1 and id = $2 and status = 'running'",
            job_id,
            self._cipher.seal(progress),
            tell=self._noted.get(job_id) != progress,  # most looks find what they found before
        )
        if done:
            self._noted[job_id] = progress

    async def show(self, job_id: str, steps: list[Step]) -> None:
        await self._change(
            "update jobs set steps = $3 where user_id = $1 and id = $2 and status = 'running'",
            job_id,
            self._cipher.seal(write_steps(steps)),
        )

    async def checked(self, job_id: str, at: datetime, next_at: datetime) -> None:
        await self._change(
            "update jobs set checked_at = $3, next_at = $4 "
            "where user_id = $1 and id = $2 and status = 'running'",
            job_id,
            at,
            next_at,
            tell=next_at - at >= WORTH_TELLING,
        )

    async def ran(self, job_id: str, result: str) -> None:
        await self._change(
            "update jobs set result = $3, unseen = true "
            "where user_id = $1 and id = $2 and status = 'running'",
            job_id,
            self._cipher.seal(result),
        )

    async def looked(self, job_id: str, at: datetime, told: str) -> bool:
        return await self._change(
            "update jobs set looked_at = $3, told = $4, misses = 0 "
            "where user_id = $1 and id = $2 and status = 'running'",
            job_id,
            at,
            self._cipher.seal(told),
        )

    async def missed(self, job_id: str) -> int:
        async with self._database.connection(self._user_id) as db:
            misses = await db.fetchval(
                "update jobs set misses = misses + 1 "
                "where user_id = $1 and id = $2 and status = 'running' returning misses",
                self._user_id,
                UUID(job_id),
            )
        return misses or 0

    async def seen(self, ids: list[str]) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update jobs set unseen = false where user_id = $1 and id = any($2::uuid[])",
                self._user_id,
                [UUID(i) for i in ids],
            )
        self._tell()

    async def claim_message(
        self, job_id: str, person: Person, step: int, text: str, at: datetime
    ) -> bool:
        return await self._change(
            "insert into job_messages (job_id, chat_id, person, step, text, state, at) "
            "select id, $3, $4, $5, $6, 'sending', $7 from jobs "
            "where user_id = $1 and id = $2 and status = 'running' for share "
            "on conflict do nothing",
            job_id,
            person.chat_id,
            person.name,
            step,
            self._cipher.seal(text),
            at,
        )

    async def settle_message(
        self, job_id: str, person: Person, step: int, state: MessageState, note: str = ""
    ) -> None:
        await self._change(
            "update job_messages m set state = $5, note = $6 from jobs j "
            "where j.id = m.job_id and j.user_id = $1 and j.id = $2 "
            "and m.chat_id = $3 and m.step = $4 and m.state = 'sending'",
            job_id,
            person.chat_id,
            step,
            state,
            note,
        )

    async def add_replies(self, job_id: str, person: Person, replies: list[ChatMessage]) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.executemany(
                "insert into job_messages "
                "(job_id, chat_id, person, text, state, received_id, at) "
                "select id, $3, $4, $5, 'received', $6, $7 from jobs "
                "where user_id = $1 and id = $2 and status = 'running' "
                "on conflict do nothing",
                [
                    (
                        self._user_id,
                        UUID(job_id),
                        person.chat_id,
                        person.name,
                        self._cipher.seal(r.text),
                        r.id,
                        r.at,
                    )
                    for r in replies
                ],
            )
        if replies:
            self._tell()

    def _tell(self) -> None:
        self._live.changed(self._user_id, "jobs")

    async def _change(self, statement: str, job_id: str, *values, tell: bool = True) -> bool:
        async with self._database.connection(self._user_id) as db:
            done = await db.execute(statement, self._user_id, UUID(job_id), *values)
        changed = not done.endswith(" 0")
        if changed and tell:
            self._tell()
        return changed

    def _written(self, details: Details) -> str:
        return self._cipher.seal(KINDS[kind_of(details)].dump_json(details).decode())


class PostgresJobRegistry:
    """Every user's running jobs, for the scheduler alone. It hands each to its owner's store."""

    def __init__(self, database: Postgres, keys: KnowledgeKeys) -> None:
        self._database = database
        self._keys = keys

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def running(self) -> list[Job]:
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                f"select user_id, {COLUMNS} from jobs where status = 'running' order by position"
            )
        jobs = []
        for row in rows:
            try:
                jobs.append(_job(row, self._keys.of(str(row["user_id"]))))
            except DomainError as error:  # it must not keep everyone else's from running
                logging.getLogger("assistant").error("Job %s was left out: %s", row["id"], error)
        return jobs

    async def owner(self, job_id: str) -> str | None:
        async with self._database.system_connection() as db:
            owner = await db.fetchval("select user_id from jobs where id = $1", UUID(job_id))
        return str(owner) if owner else None


def _job(row, cipher: Cipher, messages: Iterable = ()) -> Job:
    values = {k: v for k, v in dict(row).items() if k != "user_id"}
    for sealed in ("title", "details", "progress", "result", "told"):
        values[sealed] = cipher.open(values[sealed])
    values["steps"] = read_steps(cipher.open(values["steps"]))
    values["details"] = KINDS[values.pop("kind")].validate_json(values["details"])
    values["id"] = str(values["id"])
    values["conversation_id"] = str(values["conversation_id"] or "")
    job = Job(**values)
    kept = [
        JobMessage(
            **{k: v for k, v in dict(m).items() if k not in ("job_id", "text")},
            text=cipher.open(m["text"]),
        )
        for m in messages
    ]
    return replace(job, messages=kept)
