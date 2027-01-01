"""Deletes what is too old, for everyone, also for those who do not use the app any more.

Memories, the team chart and its changes stay. The record of what the app did has rules of its own
in traces.py.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta

from assistant.domain.policies import arrivals, notes
from assistant.domain.policies.access import KEEP_EXCHANGE
from assistant.infrastructure.persistence import changes, conversations, queue, ratings, runs
from assistant.infrastructure.persistence.postgres import Postgres

KEEP_JOB = timedelta(days=30)  # after its end, like chats: it can hold private replies
KEEP_RECORD = timedelta(days=365)  # who asked about whom, and what was approved
AT_ONCE = 1000  # rows, so that no statement takes too long
FIRST_AFTER = 10 * 60  # seconds after the start, when the app is busy enough
A_DAY = 24 * 60 * 60
log = logging.getLogger("assistant")


@dataclass(frozen=True)
class Rule:
    """`old` says which rows go; $1 is how long they are kept."""

    name: str
    table: str
    old: str
    keep: timedelta


# What waits for a click or an answer lapses after days at most, so nothing this old still waits.
RULES = (
    Rule("Chats", "conversations", "t.updated_at < now() - $1::interval", conversations.KEEP),
    Rule("Prepared changes", "changes", "t.created_at < now() - $1::interval", changes.KEEP),
    Rule(
        "Follow-ups and their messages",
        "jobs",
        # A chat that is kept shows the cards of its follow-ups. Both are kept as long.
        "t.status <> 'running' and coalesce(t.finished_at, t.created_at) < now() - $1::interval "
        "and not exists (select 1 from conversations c where c.id = t.conversation_id "
        "and c.user_id = t.user_id and c.updated_at >= now() - $1::interval)",
        KEEP_JOB,
    ),
    Rule(
        "Colleague requests",
        "bot_requests",
        "coalesce(t.decided_at, t.expires_at) < now() - $1::interval",
        KEEP_EXCHANGE,
    ),
    Rule("Questions and answers", "exchanges", "t.at < now() - $1::interval", KEEP_EXCHANGE),
    Rule("New messages", "arrivals", "t.created_at < now() - $1::interval", arrivals.KEEP),
    Rule("Approvals", "actions", "t.created_at < now() - $1::interval", KEEP_RECORD),
    Rule("Access log", "access_log", "t.at < now() - $1::interval", KEEP_RECORD),
    Rule("Rated answers", "ratings", "t.created_at < now() - $1::interval", ratings.KEEP),
    Rule("Waiting messages", "queued_questions", "t.created_at < now() - $1::interval", queue.KEEP),
    Rule("Interrupted questions", "runs", "t.created_at < now() - $1::interval", runs.KEEP),
)


class Cleanup:
    def __init__(
        self, database: Postgres, enabled: bool = False, keep_notes: timedelta = notes.KEEP
    ) -> None:
        self._database = database
        old = "t.updated_at < now() - $1::interval"
        self._rules = (*RULES, Rule("Notes about chats", "chat_notes", old, keep_notes))
        self._enabled = enabled  # otherwise it only says what it would delete
        self._task: asyncio.Task | None = None

    async def report(self) -> dict[str, int]:
        """How many rows are too old. Changes nothing."""
        found = {}
        for rule in self._rules:
            async with self._database.system_connection() as db:
                found[rule.name] = await db.fetchval(
                    f"select count(*) from {rule.table} t where {rule.old}", rule.keep
                )
        return found

    async def delete(self) -> dict[str, int]:
        return {rule.name: await self._delete(rule) for rule in self._rules}

    async def _delete(self, rule: Rule) -> int:
        total = 0
        while True:
            async with self._database.system_connection() as db:
                done = await db.execute(
                    f"delete from {rule.table} where id in "
                    f"(select t.id from {rule.table} t where {rule.old} limit {AT_ONCE})",
                    rule.keep,
                )
            count = int(done.split()[-1])
            total += count
            if count < AT_ONCE:
                return total

    def open(self) -> None:
        if self._database.configured:
            self._task = asyncio.create_task(self._daily())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _daily(self) -> None:
        await asyncio.sleep(FIRST_AFTER)
        while True:
            try:
                found = await (self.delete() if self._enabled else self.report())
                said = ", ".join(f"{name}: {n}" for name, n in found.items() if n) or "nothing"
                log.info("Old data %s: %s", "deleted" if self._enabled else "to delete", said)
            except Exception as error:
                log.warning("Deleting old data failed: %s", type(error).__name__)
            await asyncio.sleep(A_DAY)
