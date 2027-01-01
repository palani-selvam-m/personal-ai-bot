"""Traces in the database. Reading them shows what everyone did, so it is for administrators."""

from collections.abc import Sequence
from dataclasses import astuple, fields
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from assistant.domain.entities.trace import Step, Trace
from assistant.infrastructure.persistence.postgres import Postgres

KEEP_TRACES = timedelta(days=365)
KEEP_STEPS = timedelta(days=90)
PAGE = 50
EVENTS = ("sign_in", "sign_out", "connect", "disconnect")
TRACE = [f.name for f in fields(Trace)]
STEP = [f.name for f in fields(Step)]
UUIDS = ("user_id", "conversation_id")
# What use can be added up by. Work that a chat led to later counts for that chat.
CHAT = "coalesce(t.conversation_id, c.conversation_id)"
GROUPS = {
    "chat": CHAT,
    "person": "coalesce(u.name, '')",
    "day": "to_char(t.started_at at time zone $2, 'YYYY-MM-DD')",
    "work": "t.kind",
    "error": "x.error",
    "request": "t.id",
    "model": "x.model",
    "tool": "x.name",
}
SORTS = {
    "tokens": "input_tokens + output_tokens desc",
    "cost": "cost desc",
    "failures": "failures desc",
    "slowest": "slowest desc",
    "count": "count desc",
    "latest": "latest desc",
}


def _insert(table: str, columns: list[str], then: str) -> str:
    """Someone who was deleted meanwhile must not keep the rest from being saved."""
    values = ", ".join(
        f"(select u.id from app_users u where u.id = ${n})" if column == "user_id" else f"${n}"
        for n, column in enumerate(columns, 1)
    )
    return f"insert into {table} ({', '.join(columns)}) values ({values}) on conflict {then}"


SAVE_TRACE = _insert(
    "traces",
    TRACE,
    "(id) do update set " + ", ".join(f"{c} = excluded.{c}" for c in TRACE if c != "id"),
)
SAVE_STEP = _insert("trace_steps", [*STEP, "position"], "do nothing")


class PostgresTraces:
    def __init__(self, database: Postgres) -> None:
        self._database = database

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def save(self, traces: list[tuple[Trace, list[Step]]]) -> None:
        async with self._database.system_connection() as db:
            for trace, steps in traces:
                await db.execute(SAVE_TRACE, *_values(TRACE, trace))
                rows = [(*_values(STEP, step), n) for n, step in enumerate(steps)]
                await db.executemany(SAVE_STEP, rows)

    async def interrupted(self) -> None:
        """What was under way when the app stopped. Called before anything new is saved."""
        async with self._database.system_connection() as db:
            await db.execute("update traces set status = 'interrupted' where status = 'running'")

    async def clean(self) -> None:
        async with self._database.system_connection() as db:
            await db.execute(
                "delete from trace_steps where started_at < now() - $1::interval", KEEP_STEPS
            )
            await db.execute(
                "delete from traces where started_at < now() - $1::interval", KEEP_TRACES
            )

    async def usage(
        self,
        days: int,
        zone: str,
        by: Sequence[str] = (),
        sort: str = "tokens",
        *,
        person: str = "",
        chat: str = "",
        failed: bool = False,
    ) -> list[dict]:
        """Use added up in any way of GROUPS: one row for each group, or a single one for all.

        By model or tool the single calls are added up, otherwise whole requests. What is still
        under way is left out. `person` is an ID."""
        groups = ", ".join(f"{GROUPS[name]} as {_quoted(name)}" for name in by)
        steps = {"model": "('ai')", "tool": "('tool', 'connection')"}
        kinds = next((steps[name] for name in by if name in steps), "")
        source, sums = "traces x join traces t on t.id = x.id", (
            "coalesce(sum(x.ai_calls), 0) as ai_calls, "
            "count(*) filter (where x.kind = 'question') as questions, "
            "coalesce(sum(x.unpriced), 0) as unpriced"
        )
        if kinds:
            source, sums = "trace_steps x join traces t on t.id = x.trace_id", (
                "count(*) filter (where x.kind = 'ai' and x.cost is null) as unpriced"
            )
        statement = (
            f"select {groups + ', ' if groups else ''}{sums}, count(*) as count, "
            "count(*) filter (where x.status in ('failed', 'interrupted')) as failures, "
            "coalesce(sum(x.input_tokens), 0) as input_tokens, "
            "coalesce(sum(x.output_tokens), 0) as output_tokens, "
            "coalesce(sum(x.cost), 0) as cost, avg(x.seconds) as seconds, "
            "coalesce(max(x.seconds), 0) as slowest, max(x.started_at) as latest "
            f"from {source} left join traces c on c.id = t.cause "
            "left join app_users u on u.id = x.user_id "
            "where x.started_at > now() - $1::interval and x.status <> 'running' "
            "and $2::text is not null and t.kind <> all($3) "
            "and ($4::uuid is null or x.user_id = $4) "
            f"and ($5::uuid is null or {CHAT} = $5) "
            "and (not $6 or x.status in ('failed', 'interrupted')) "
        )
        if kinds:
            statement += f"and x.kind in {kinds} "
        if by:
            statement += f"group by {', '.join(str(n) for n in range(1, len(by) + 1))} "
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                f"select * from ({statement}) s order by {SORTS[sort]} limit $7",
                timedelta(days=days),
                zone,
                list_of(EVENTS),
                UUID(person) if person else None,
                UUID(chat) if chat else None,
                failed,
                PAGE + 1,
            )
        return [_row(r) for r in rows]

    async def list(
        self,
        days: int,
        *,
        events: bool = False,
        person: str = "",
        kind: str = "",
        status: str = "",
        before: str = "",
    ) -> list[dict]:
        """The latest first, and at most a page. `before`: the last one of the page before."""
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select t.*, coalesce(u.name, '') as person, coalesce(r.rating, '') as rating "
                "from traces t left join app_users u on u.id = t.user_id "
                "left join ratings r on r.trace = t.id and r.user_id = t.user_id "
                "where t.started_at > now() - $1::interval and (t.kind = any($2)) = $3 "
                "and ($4::uuid is null or t.user_id = $4) and ($5 = '' or t.kind = $5) "
                "and ($6 = '' or t.status = $6) and ($7 = '' or (t.started_at, t.id) < "
                "(select b.started_at, b.id from traces b where b.id = $7)) "
                "order by t.started_at desc, t.id desc limit $8",
                timedelta(days=days),
                list_of(EVENTS),
                events,
                UUID(person) if person else None,
                kind,
                status,
                before,
                PAGE + 1,
            )
        return [_row(r) for r in rows]

    async def one(self, trace_id: str) -> dict | None:
        """With its steps, what it came from and what it led to."""
        named = (
            "select t.*, coalesce(u.name, '') as person from traces t "
            "left join app_users u on u.id = t.user_id where "
        )
        async with self._database.system_connection() as db:
            row = await db.fetchrow(named + "t.id = $1", trace_id)
            if row is None:
                return None
            steps = await db.fetch(
                "select s.*, coalesce(u.name, '') as person from trace_steps s "
                "left join app_users u on u.id = s.user_id "
                "where s.trace_id = $1 order by s.position",
                trace_id,
            )
            cause = row["cause"] and await db.fetchrow(named + "t.id = $1", row["cause"])
            led_to = await db.fetch(
                named + "t.cause = $1 order by t.started_at limit $2", trace_id, PAGE
            )
        return {
            **_row(row),
            "steps": [_row(s) for s in steps],
            "cause": _row(cause) if cause else None,
            "led_to": [_row(r) for r in led_to],
        }

    async def overview(self, days: int) -> dict:
        """AI use counts for the person whose assistant did it, and the rest for who began it."""
        since = timedelta(days=days)
        async with self._database.system_connection() as db:

            async def read(statement: str, *values) -> list[dict]:
                return [_row(r) for r in await db.fetch(statement, since, *values)]

            totals = await read(
                "select count(*) filter (where kind = 'question') as questions, "
                "count(*) filter (where status in ('failed', 'interrupted')) as failures, "
                "count(distinct user_id) as people, "
                "percentile_cont(0.5) within group (order by seconds) "
                "filter (where kind = 'question' and status = 'done') as typical, "
                "max(seconds) filter (where kind = 'question' and status = 'done') as slowest, "
                "coalesce(sum(ai_calls), 0) as ai_calls, "
                "coalesce(sum(input_tokens), 0) as input_tokens, "
                "coalesce(sum(output_tokens), 0) as output_tokens, "
                "coalesce(sum(cost), 0) as cost, coalesce(sum(unpriced), 0) as unpriced "
                "from traces where started_at > now() - $1::interval and kind <> all($2)",
                list_of(EVENTS),
            )
            people = await read(
                "select u.id as user_id, u.name as person, "
                "coalesce(t.questions, 0) as questions, coalesce(t.failures, 0) as failures, "
                "(select max(x.started_at) from traces x where x.user_id = u.id "
                "and x.kind = 'sign_in' and x.status = 'done') as last_sign_in, "
                "coalesce(s.tokens, 0) as tokens, coalesce(s.cost, 0) as cost, "
                "coalesce(s.unpriced, 0) as unpriced from app_users u "
                "left join (select user_id, count(*) filter (where kind = 'question') as questions,"
                " count(*) filter (where status in ('failed', 'interrupted')"
                " and kind <> all($2)) as failures"
                " from traces where started_at > now() - $1::interval group by user_id) t"
                " on t.user_id = u.id "
                "left join (select user_id, sum(coalesce(input_tokens, 0)"
                " + coalesce(output_tokens, 0)) as tokens, sum(cost) as cost,"
                " count(*) filter (where cost is null) as unpriced from trace_steps"
                " where kind = 'ai' and started_at > now() - $1::interval group by user_id) s"
                " on s.user_id = u.id "
                "where t.user_id is not null or s.user_id is not null "
                "order by coalesce(s.cost, 0) desc, u.name",
                list_of(EVENTS),
            )
            models = await read(
                "select model as name, count(*) as calls, sum(coalesce(input_tokens, 0)) as "
                "input_tokens, sum(coalesce(output_tokens, 0)) as output_tokens, "
                "coalesce(sum(cost), 0) as cost, count(*) filter (where cost is null) as unpriced, "
                "count(*) filter (where status = 'failed') as failures from trace_steps "
                "where kind = 'ai' and started_at > now() - $1::interval "
                "group by model order by cost desc, calls desc"
            )
            work = await read(
                "select kind as name, count(*) as calls, "
                "sum(input_tokens + output_tokens) as tokens, sum(cost) as cost, "
                "sum(unpriced) as unpriced, avg(seconds) as seconds "
                "from traces where started_at > now() - $1::interval and kind <> all($2) "
                "group by kind order by cost desc, calls desc",
                list_of(EVENTS),
            )
            tools = await read(
                "select name, count(*) as calls, avg(seconds) as seconds, "
                "max(seconds) as slowest, count(*) filter (where status = 'failed') as failures "
                "from trace_steps where kind in ('tool', 'connection') "
                "and started_at > now() - $1::interval group by name "
                "order by failures desc, seconds desc limit 20"
            )
            # Only how many. What they were about is in the requests, and never the texts.
            ratings = await read(
                "select count(*) filter (where rating = 'up') as good, "
                "count(*) filter (where rating = 'down') as bad, "
                "count(*) filter (where allowed) as examples "
                "from ratings where created_at > now() - $1::interval"
            )
        return {
            "totals": totals[0],
            "ratings": ratings[0],
            "people": people,
            "models": models,
            "work": work,
            "tools": tools,
        }


def _quoted(name: str) -> str:
    return f'"{name}"'


def list_of(names: tuple[str, ...]) -> list[str]:
    return [*names]


def _values(names: list[str], what: Trace | Step) -> list:
    pairs = zip(names, astuple(what), strict=True)
    return [(UUID(v) if v else None) if name in UUIDS else v for name, v in pairs]


def _row(row) -> dict:
    """Ready for the page: money as a number, IDs as text."""
    values = dict(row)
    for name, value in values.items():
        if isinstance(value, Decimal):  # also what PostgreSQL makes of a sum
            values[name] = float(value) if name == "cost" else int(value)
        elif name in UUIDS:
            values[name] = str(value or "")
    return values
