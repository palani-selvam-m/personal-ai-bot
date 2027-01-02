"""The record of what the app did, in a real database. See test_persistence.py."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from assistant.application.tracing import Tracer
from assistant.domain.entities.job import Job, Schedule
from assistant.domain.entities.trace import Step, Trace
from assistant.domain.policies.access import RequestType
from assistant.domain.policies.health import PARTS, window
from assistant.infrastructure.persistence.requests import PostgresRequests
from assistant.infrastructure.persistence.traces import GROUPS, PAGE, SORTS, PostgresTraces
from tests.integration.test_persistence import ID, KEYS, jobs_of, needs_server, with_database

A, B = ID["asha"], ID["ravi"]
NOW = datetime.now(UTC)


def trace(**values):
    start = {"kind": "question", "name": "chat", "started_at": NOW, "user_id": A, "status": "done"}
    return Trace(**{"id": uuid.uuid4().hex, "seconds": 2, **start, **values})


def call(of, **values):
    start = {"kind": "ai", "name": "chat", "started_at": of.started_at, "user_id": of.user_id}
    start |= {"model": "m", "input_tokens": 100, "output_tokens": 10, "cost": Decimal("0.001")}
    made = Step(uuid.uuid4().hex[:16], of.id, **{**start, "status": "done", **values})
    return made


@needs_server
def test_a_trace_is_kept_with_its_steps_and_links():
    async def test(database):
        traces = PostgresTraces(database)
        asked = trace(conversation_id=str(uuid.uuid4()), ai_calls=2, cost=Decimal("0.00391"))
        first = call(asked, name="plan")
        second = call(asked, parent_id=first.id, user_id=B)
        await traces.save([(replace(asked, status="running"), [])])
        await traces.save([(asked, [first, second])])
        later = trace(kind="draft", cause=asked.id, user_id=B)
        await traces.save([(later, [])])
        found = await traces.one(asked.id)
        assert (found["status"], found["person"], found["cost"]) == ("done", "Asha", 0.00391)
        assert [(s["name"], s["person"]) for s in found["steps"]] == [
            ("plan", "Asha"), ("chat", "Ravi"),
        ]  # fmt: skip
        assert [t["id"] for t in found["led_to"]] == [later.id]
        assert (await traces.one(later.id))["cause"]["id"] == asked.id
        assert await traces.one("f" * 32) is None

    with_database(test)


@needs_server
def test_lists_filter_and_go_on_where_the_page_before_ended():
    async def test(database):
        traces = PostgresTraces(database)
        made = [trace(started_at=NOW - timedelta(minutes=n // 2)) for n in range(PAGE + 5)]
        sign_in = trace(kind="sign_in", name="google", user_id="", status="failed")
        old = trace(started_at=NOW - timedelta(days=20), user_id=B, status="failed")
        await traces.save([(t, []) for t in (*made, sign_in, old)])
        first = await traces.list(7)
        assert len(first) == PAGE + 1  # one more, which says that there is another page
        rest = await traces.list(7, before=first[PAGE - 1]["id"])
        assert {t["id"] for t in (*first[:PAGE], *rest)} == {t.id for t in made}
        assert [t["id"] for t in await traces.list(7, events=True)] == [sign_in.id]
        assert [t["id"] for t in await traces.list(30, person=B)] == [old.id]
        assert [t["id"] for t in await traces.list(30, status="failed")] == [old.id]
        assert await traces.list(30, kind="weekly") == []

    with_database(test)


async def metrics_of(database, name="24h", now=None):
    return await PostgresTraces(database).metrics(window(name, now or datetime.now(UTC)), "UTC")


@needs_server
def test_the_metrics_count_ai_use_for_whose_assistant_did_it():
    async def test(database):
        traces = PostgresTraces(database)
        asked = trace(ai_calls=3, input_tokens=300, output_tokens=30, cost=Decimal("0.002"))
        asked.unpriced = 1
        steps = [
            call(asked),
            call(asked, user_id=B),
            call(asked, user_id=B, cost=None, model="new"),
            call(asked, kind="tool", name="get_list", status="failed", seconds=3, cost=None),
        ]
        bad = trace(status="failed", user_id=B, seconds=9, error="TimeoutError")
        sign_in = trace(kind="sign_in", name="google")
        refused = trace(kind="connect", name="teams", status="failed")
        under_way = trace(kind="weekly", status="running")
        await traces.save(
            [(asked, steps), (bad, []), (sign_in, []), (refused, []), (under_way, [])]
        )
        found = await metrics_of(database)
        totals = found["totals"]
        assert (totals["requests"], totals["questions"], totals["failures"]) == (3, 2, 1)
        assert (totals["running"], totals["people"]) == (1, 2)
        assert (totals["typical"], totals["cost"], totals["unpriced"]) == (2, 0.002, 1)
        people = {p["person"]: p for p in found["people"]}
        assert (people["Asha"]["failures"], people["Ravi"]["failures"]) == (0, 1)
        assert (people["Asha"]["tokens"], people["Ravi"]["tokens"]) == (110, 220)
        assert people["Asha"]["last_sign_in"] == NOW and people["Ravi"]["unpriced"] == 1
        assert {m["name"]: m["calls"] for m in found["models"]} == {"m": 2, "new": 1}
        assert [(t["name"], t["failures"]) for t in found["tools"]] == [("get_list", 1)]
        assert {(a["name"], a["calls"]) for a in found["apps"]} == {("erp", 1), ("ai", 3)}
        assert [w["name"] for w in found["work"]] == ["question", "weekly"]
        assert [(r["name"], r["count"]) for r in found["reasons"]] == [("TimeoutError", 1)]
        assert [(g["from"], g["count"]) for g in found["lengths"] if g["count"]] == [(0, 1)]
        assert found["running"] == {"count": 1, "since": NOW}
        assert sum(h["count"] for h in found["hours"]) == 2

    with_database(test)


@needs_server
@pytest.mark.parametrize("name", ["1h", "24h", "7d", "30d"])
def test_every_request_is_in_one_part_or_in_the_time_before(name):
    now = datetime(2027, 1, 20, 15, 20, tzinfo=UTC)
    over = window(name, now)

    async def test(database):
        traces = PostgresTraces(database)
        first, last, before, gap, later = (
            trace(started_at=at, seconds=n, cost=Decimal(n))
            for n, at in enumerate([
                over.edges[0], now, over.earlier, over.edges[0] - timedelta(seconds=1),
                now + timedelta(seconds=1),
            ], 1)
        )  # fmt: skip
        await traces.save([(t, []) for t in (first, last, before, gap, later)])
        found = await metrics_of(database, name, now)
        parts = found["parts"]
        assert len(parts) == PARTS[name][0]
        assert (parts[0]["cost"], parts[0]["typical"], parts[0]["slow"]) == (1, 1, 1)
        assert (parts[-1]["cost"], parts[-1]["costs"]) == (2, {"question": 2})
        assert found["totals"]["questions"] == sum(p["questions"] for p in parts) == 2
        # The time before is compared only as far as this one has come, so the gap is left out.
        assert (found["before"]["questions"], found["before"]["cost"]) == (1, 3)

    with_database(test)


@needs_server
def test_lookups_are_compared_with_how_long_they_usually_take():
    async def test(database):
        traces = PostgresTraces(database)
        then = trace(started_at=NOW - timedelta(days=3))
        now = trace()
        of = {"kind": "tool", "name": "teams_get_messages", "cost": None}
        await traces.save([
            (then, [call(then, **of, seconds=1)]), (now, [call(now, **of, seconds=5)]),
        ])  # fmt: skip
        found = await metrics_of(database)
        assert [(t["name"], t["typical"], t["usual"]) for t in found["tools"]] == [
            ("teams_get_messages", 5, 1)
        ]
        assert [(a["name"], a["typical"], a["usual"]) for a in found["apps"]] == [("teams", 5, 1)]

    with_database(test)


@needs_server
def test_a_list_can_be_narrowed_to_what_a_chart_shows():
    async def test(database):
        traces = PostgresTraces(database)
        hour = timedelta(hours=1)
        slow = trace(seconds=90, started_at=NOW - 3 * hour)
        cut = trace(status="interrupted", started_at=NOW - 2 * hour)
        late = trace(status="failed", error="TimeoutError", started_at=NOW - hour)
        good = trace()
        tool = {"kind": "tool", "name": "get_list"}
        steps = [call(slow, **tool)], [], [], [call(good, **tool, status="failed")]
        await traces.save(list(zip((slow, cut, late, good), steps, strict=True)))

        async def ids(**wanted):
            return [t["id"] for t in await traces.list(7, **wanted)]

        assert await ids(status="bad") == [late.id, cut.id]
        assert await ids(error="TimeoutError") == [late.id]
        assert await ids(error="", status="bad") == [cut.id]
        assert await ids(since=NOW - 2 * hour, until=NOW - hour) == [cut.id]
        assert await ids(lookup="get_list") == [good.id, slow.id]
        assert await ids(lookup="get_list", status="bad") == [good.id]
        assert (await ids(slowest=True))[0] == slow.id

    with_database(test)


@needs_server
def test_without_any_activity_everything_is_zero():
    async def test(database):
        found = await metrics_of(database)
        assert (found["totals"]["questions"], found["totals"]["cost"], found["people"]) == (
            0, 0, [],
        )  # fmt: skip
        assert found["totals"]["typical"] is None and len(found["parts"]) == 24

    with_database(test)


@needs_server
def test_what_is_old_goes_and_what_was_cut_off_is_marked():
    async def test(database):
        traces = PostgresTraces(database)
        ages = {days: trace(started_at=NOW - timedelta(days=days)) for days in (1, 100, 400)}
        await traces.save([(t, [call(t)]) for t in ages.values()])
        cut = trace(status="running")
        await traces.save([(cut, [])])
        await traces.interrupted()
        await traces.clean()
        assert (await traces.one(cut.id))["status"] == "interrupted"
        left = {days: await traces.one(t.id) for days, t in ages.items()}
        assert [len(left[1]["steps"]), len(left[100]["steps"]), left[400]] == [1, 0, None]

    with_database(test)


@needs_server
def test_someone_deleted_meanwhile_does_not_stop_the_rest_from_being_saved():
    async def test(database):
        traces = PostgresTraces(database)
        gone, kept = trace(user_id=str(uuid.uuid4())), trace()
        await traces.save([(gone, [call(gone)]), (kept, [])])
        assert (await traces.one(gone.id))["user_id"] == ""
        assert await traces.one(kept.id)

    with_database(test)


@needs_server
def test_jobs_and_questions_remember_what_they_began_with():
    class Sink:
        def begun(self, trace):
            pass

        def ended(self, trace, steps):
            pass

    async def test(database):
        with Tracer(Sink(), A).trace("question", "chat") as asked:
            await jobs_of(database, "asha").add(
                [Job("Weekly", Schedule("?", ["mon"], "10:00"))], None
            )
            request = str(uuid.uuid4())
            await PostgresRequests(database, KEYS).create(
                request, A, B, [RequestType.TASK_STATUS], "?"
            )
        (job,) = await jobs_of(database, "asha").recent()
        kept = await PostgresRequests(database, KEYS).get(request)
        assert job.trace == kept.trace == asked.id

    with_database(test)


@needs_server
def test_use_is_added_up_in_any_way():
    async def test(database):
        traces = PostgresTraces(database)
        chat, other = str(uuid.uuid4()), str(uuid.uuid4())
        used = {"ai_calls": 1, "input_tokens": 100, "output_tokens": 10}
        first = trace(conversation_id=chat, **used)
        later = trace(kind="chain", cause=first.id, **used)  # work that the chat led to
        bad = trace(conversation_id=other, user_id=B, status="failed", error="TimeoutError")
        await traces.save([(first, [call(first), call(first, kind="tool", name="get_list")]),
                           (later, [call(later)]), (bad, []),
                           (trace(conversation_id=chat, status="running", **used), []),
                           (trace(kind="sign_in"), [])])  # fmt: skip

        async def use(*by, sort="tokens", **only):
            return await traces.usage(7, "Asia/Kolkata", by, sort, **only)

        (total,) = await use()
        assert (total["count"], total["questions"], total["failures"]) == (3, 2, 1)
        (this,) = await use(chat=chat)
        assert (this["count"], this["input_tokens"], this["output_tokens"]) == (2, 200, 20)
        assert [str(r["chat"]) for r in await use("chat")] == [chat, other]
        assert (await use(person=B))[0]["count"] == 1
        assert [r["error"] for r in await use("error", failed=True)] == ["TimeoutError"]
        (model,) = await use("model", chat=chat)
        assert (model["model"], model["count"], model["input_tokens"]) == ("m", 2, 200)
        assert [(r["tool"], r["count"]) for r in await use("tool")] == [("get_list", 1)]
        for by in GROUPS:
            for sort in SORTS:
                assert await use(by, "day" if by != "day" else "person", sort=sort)
        assert (await traces.usage(7, "UTC", chat=str(uuid.uuid4())))[0]["count"] == 0

    with_database(test)
