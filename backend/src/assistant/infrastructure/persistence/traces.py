"""Traces in the database. Reading them shows what everyone did, so it is for administrators."""

from collections.abc import Sequence
from dataclasses import astuple, fields
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from uuid import UUID

from assistant.domain.entities.trace import Step, Trace
from assistant.domain.policies.health import Window
from assistant.infrastructure.persistence.postgres import Postgres

KEEP_TRACES = timedelta(days=365)
KEEP_STEPS = timedelta(days=90)
PAGE = 50
SLOWEST = 10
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


# What is counted on the monitoring page. Only what is over can have failed.
SUMS = (
    "count(*) as requests, count(*) filter (where kind = 'question') as questions, "
    "count(*) filter (where status in ('failed', 'interrupted')) as failures, "
    "count(*) filter (where status = 'running') as running, "
    "coalesce(sum(seconds), 0) as seconds, coalesce(sum(ai_calls), 0) as ai_calls, "
    "coalesce(sum(input_tokens), 0) as input_tokens, "
    "coalesce(sum(output_tokens), 0) as output_tokens, "
    "coalesce(sum(cost), 0) as cost, coalesce(sum(unpriced), 0) as unpriced"
)
ADDED = (
    "requests", "questions", "failures", "running", "seconds", "ai_calls", "input_tokens",
    "output_tokens", "cost", "unpriced",
)  # fmt: skip
TIMES = (
    "percentile_cont(0.5) within group (order by seconds) as typical, "
    "percentile_cont(0.95) within group (order by seconds) as slow"
)
ANSWERED = "kind = 'question' and status = 'done' and started_at >= $1 and started_at <= $2"
LENGTHS = [0, 5, 10, 20, 30, 60, 120]  # seconds: where the groups of answer times begin
WEEK = timedelta(days=7)
# The app that a lookup went to. The ERP's tools have names of their own.
APP = (
    "case when kind = 'ai' then 'ai' when split_part(name, '_', 1) in "
    "('teams', 'gmail', 'outlook', 'autobot') then split_part(name, '_', 1) else 'erp' end"
)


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
        since: datetime | None = None,
        until: datetime | None = None,
        error: str | None = None,
        lookup: str = "",
        slowest: bool = False,
    ) -> list[dict]:
        """The latest first, and at most a page. `before`: the last one of the page before.

        `status` "bad" is failed or interrupted; with a `lookup`, that the lookup failed.
        `slowest`: only the few that took longest."""
        order, most = ("seconds desc", SLOWEST) if slowest else ("started_at desc", PAGE + 1)
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select t.*, coalesce(u.name, '') as person, coalesce(r.rating, '') as rating "
                "from traces t left join app_users u on u.id = t.user_id "
                "left join ratings r on r.trace = t.id and r.user_id = t.user_id "
                "where t.started_at >= coalesce($9, now() - $1::interval) "
                "and ($10::timestamptz is null or t.started_at < $10) "
                "and (t.kind = any($2)) = $3 "
                "and ($4::uuid is null or t.user_id = $4) and ($5 = '' or t.kind = $5) "
                "and ($6 = '' or t.status = $6 or ($6 = 'bad' and ($12 <> '' "
                "or t.status in ('failed', 'interrupted')))) "
                "and ($11::text is null or t.error = $11) "
                "and ($12 = '' or exists (select from trace_steps s where s.trace_id = t.id "
                "and s.kind in ('tool', 'connection') and s.name = $12 "
                "and ($6 <> 'bad' or s.status = 'failed'))) and ($7 = '' or (t.started_at, t.id) < "
                "(select b.started_at, b.id from traces b where b.id = $7)) "
                f"order by t.{order}, t.id desc limit $8",
                timedelta(days=days),
                list_of(EVENTS),
                events,
                UUID(person) if person else None,
                kind,
                status,
                before,
                most,
                since,
                until,
                error,
                lookup,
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

    async def metrics(self, window: Window, zone: str) -> dict:
        """Everything of the monitoring page, for the parts of this window and the one before it.

        AI use counts for the person whose assistant did it, and the rest for who began it."""
        since, now, events = window.since, window.now, list_of(EVENTS)
        async with self._database.system_connection() as db:

            async def read(statement: str, *values) -> list[dict]:
                return [_row(r) for r in await db.fetch(statement, *values)]

            kinds = await read(
                f"select width_bucket(started_at, $4::timestamptz[]) as part, kind as name, {SUMS} "
                "from traces where started_at >= $1 and started_at <= $2 and kind <> all($3) "
                "group by 1, 2",
                since, now, events, list(window.edges),
            )  # fmt: skip
            # Once for each part, and once (null) for all of it.
            times = await read(
                f"select width_bucket(started_at, $3::timestamptz[]) as part, {TIMES}, "
                f"max(seconds) as slowest from traces where {ANSWERED} "
                "group by grouping sets ((1), ())",
                since, now, list(window.edges),
            )  # fmt: skip
            earlier = (window.earlier, window.earlier_end)
            before = await read(
                f"select {SUMS} from traces "
                "where started_at >= $1 and started_at <= $2 and kind <> all($3)",
                *earlier, events,
            )  # fmt: skip
            before_times = await read(f"select {TIMES} from traces where {ANSWERED}", *earlier)
            lengths = await read(
                "select width_bucket(seconds, $3::float8[]) as part, count(*) as count "
                f"from traces where {ANSWERED} group by 1",
                since, now, LENGTHS,
            )  # fmt: skip
            hours = await read(
                "select extract(isodow from started_at at time zone $3)::int as day, "
                "extract(hour from started_at at time zone $3)::int as hour, count(*) as count "
                "from traces where kind = 'question' and started_at > $1 and started_at <= $2 "
                "group by 1, 2",
                now - WEEK, now, zone,
            )  # fmt: skip
            reasons = await read(
                "select error as name, count(*) as count, max(started_at) as latest from traces "
                "where started_at >= $1 and started_at <= $2 and kind <> all($3) "
                "and status in ('failed', 'interrupted') group by 1 order by 2 desc, 1",
                since, now, events,
            )  # fmt: skip
            people = await read(
                "select u.id as user_id, u.name as person, "
                "coalesce(t.questions, 0) as questions, coalesce(t.requests, 0) as requests, "
                "coalesce(t.failures, 0) as failures, "
                "(select max(x.started_at) from traces x where x.user_id = u.id "
                "and x.kind = 'sign_in' and x.status = 'done') as last_sign_in, "
                "coalesce(s.tokens, 0) as tokens, coalesce(s.cost, 0) as cost, "
                "coalesce(s.unpriced, 0) as unpriced from app_users u "
                f"left join (select user_id, {SUMS} from traces"
                " where started_at >= $1 and started_at <= $2 and kind <> all($3)"
                " group by user_id) t on t.user_id = u.id "
                "left join (select user_id, sum(coalesce(input_tokens, 0)"
                " + coalesce(output_tokens, 0)) as tokens, sum(cost) as cost,"
                " count(*) filter (where cost is null) as unpriced from trace_steps"
                " where kind = 'ai' and started_at >= $1 and started_at <= $2 group by user_id) s"
                " on s.user_id = u.id "
                "where t.user_id is not null or s.user_id is not null "
                "order by questions desc, cost desc, u.name",
                since, now, events,
            )  # fmt: skip
            models = await read(
                "select model as name, count(*) as calls, sum(coalesce(input_tokens, 0)) as "
                "input_tokens, sum(coalesce(output_tokens, 0)) as output_tokens, "
                "coalesce(sum(cost), 0) as cost, count(*) filter (where cost is null) as unpriced, "
                "count(*) filter (where status = 'failed') as failures from trace_steps "
                "where kind = 'ai' and started_at >= $1 and started_at <= $2 "
                "group by model order by cost desc, calls desc",
                since, now,
            )  # fmt: skip
            tools = await read(
                _lookups("name", "kind in ('tool', 'connection')"), since, now, since - WEEK, since
            )
            failed_tools = await read(
                "select width_bucket(started_at, $3::timestamptz[]) as part, count(*) as calls, "
                "count(*) filter (where status = 'failed') as failures from trace_steps "
                "where kind in ('tool', 'connection') and started_at >= $1 and started_at <= $2 "
                "group by 1",
                since, now, list(window.edges),
            )  # fmt: skip
            hour_ago = now - timedelta(hours=1)
            apps = await read(
                _lookups(APP, "kind in ('tool', 'connection', 'ai')"),
                hour_ago, now, hour_ago - WEEK, hour_ago,
            )  # fmt: skip
            running = await read(
                "select count(*) as count, min(started_at) as since from traces "
                "where status = 'running' and started_at > $1",
                hour_ago,  # one whose end could not be saved would stay for ever
            )
            # Only how many. What they were about is in the requests, and never the texts.
            ratings = await read(
                "select count(*) filter (where rating = 'up') as good, "
                "count(*) filter (where rating = 'down') as bad, "
                "count(*) filter (where allowed) as examples "
                "from ratings where created_at >= $1 and created_at <= $2",
                since, now,
            )  # fmt: skip
        by_part = {t.pop("part"): t for t in times}
        slow = {t["part"]: t for t in failed_tools}
        none = {"typical": None, "slow": None}
        parts = []
        for n, (at, until) in enumerate(pairwise(window.edges), 1):
            mine = [k for k in kinds if k["part"] == n]
            parts.append({
                "at": at, "until": until, **_added(mine),
                "typical": by_part.get(n, none)["typical"], "slow": by_part.get(n, none)["slow"],
                "costs": {k["name"]: k["cost"] for k in mine},
                "lookups": slow.get(n, {}).get("calls", 0),
                "failed_lookups": slow.get(n, {}).get("failures", 0),
            })  # fmt: skip
        work = [
            {"name": name, **_added([k for k in kinds if k["name"] == name])}
            for name in {k["name"] for k in kinds}
        ]
        active = sum(1 for p in people if p["requests"])
        counted = {row["part"]: row["count"] for row in lengths}
        return {
            "since": since,
            "parts": parts,
            "totals": {**_added(kinds), **by_part[None], "people": active},
            "before": {**_added(before), **before_times[0]},
            "lengths": [
                {"from": low, "to": high, "count": counted.get(n, 0)}
                for n, (low, high) in enumerate(pairwise([*LENGTHS, None]), 1)
            ],
            "hours": hours,
            "reasons": reasons,
            "ratings": ratings[0],
            "people": people,
            "models": models,
            "work": sorted(work, key=lambda w: (-w["cost"], -w["requests"], w["name"])),
            "tools": tools,
            "apps": apps,
            "running": running[0],
        }


def _lookups(name: str, which: str) -> str:
    """How often and how fast from $1 to $2, and how fast that usually is, from $3 to $4."""
    return (
        f"select n.*, o.typical as usual from (select {name} as name, count(*) as calls, "
        "count(*) filter (where status = 'failed') as failures, max(seconds) as slowest, "
        "percentile_cont(0.5) within group (order by seconds) as typical from trace_steps "
        f"where {which} and started_at >= $1 and started_at <= $2 group by 1) n "
        f"left join (select {name} as name, "
        "percentile_cont(0.5) within group (order by seconds) as typical from trace_steps "
        f"where {which} and started_at >= $3 and started_at < $4 group by 1) o using (name) "
        "order by n.failures desc, n.typical desc, n.name"
    )


def _added(rows: list[dict]) -> dict:
    return {name: sum(row[name] for row in rows) for name in ADDED}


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
