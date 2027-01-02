"""The times of the monitoring page, what it calls slow or failing, and how often it is read."""

import asyncio
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from assistant.domain.policies.health import PARTS, attention, state, window
from assistant.infrastructure.live.hub import LiveHub
from assistant.infrastructure.observability import writer as writing
from assistant.infrastructure.observability.dashboard import Dashboard
from assistant.infrastructure.observability.writer import TraceWriter
from tests.unit.test_activity import Langfuse, PretendTraces, Settings, finished

KOLKATA = ZoneInfo("Asia/Kolkata")
NOW = datetime(2027, 1, 2, 15, 20, tzinfo=KOLKATA)


@pytest.mark.parametrize(
    ("name", "first", "last"),
    [
        ("1h", NOW.replace(hour=14, minute=25), NOW),
        ("24h", datetime(2027, 1, 1, 16, tzinfo=KOLKATA), NOW.replace(minute=0)),
        ("7d", datetime(2026, 12, 27, tzinfo=KOLKATA), NOW.replace(hour=0, minute=0)),
        ("30d", datetime(2026, 12, 4, tzinfo=KOLKATA), NOW.replace(hour=0, minute=0)),
    ],
)
def test_a_range_ends_with_the_part_that_is_under_way(name, first, last):
    found = window(name, NOW)
    parts, length = PARTS[name]
    assert (found.edges[0], found.edges[-2], len(found.edges)) == (first, last, parts + 1)
    assert found.edges[-1] > NOW
    assert found.since - found.earlier == NOW - found.earlier_end == length * parts


def test_hours_go_on_when_the_clocks_are_put_back():
    edges = window("24h", datetime(2026, 10, 25, 12, tzinfo=ZoneInfo("Europe/Berlin"))).edges
    assert all(b - a == timedelta(hours=1) for a, b in zip(edges, edges[1:], strict=False))


@pytest.mark.parametrize(
    ("calls", "failures", "typical", "usual", "expected"),
    [
        (0, 0, None, 4, "quiet"),
        (20, 0, 4, 4, "good"),
        (20, 0, 9, 4, "slow"),
        (4, 0, 9, 4, "good"),  # too few to tell
        (20, 0, 0.9, 0.1, "good"),  # nobody notices that
        (20, 0, 9, None, "good"),  # nothing to compare with
        (20, 2, 4, 4, "good"),
        (20, 3, 9, 4, "failing"),
        (100, 3, 4, 4, "good"),
    ],
)
def test_what_is_slow_or_failing(calls, failures, typical, usual, expected):
    assert state(calls, failures, typical, usual) == expected


def test_only_what_is_wrong_needs_a_look():
    app = {"name": "teams", "typical": 9, "usual": 4, "failures": 0, "calls": 20}
    fine, slow = {**app, "state": "good"}, {**app, "state": "slow"}
    parts = [
        {"at": n, "until": n + 1, "requests": requests, "failures": failures}
        for n, (requests, failures) in enumerate([(10, 0), (10, 4), (70, 9), (200, 10)])
    ]
    assert attention([fine], parts[:1]) == []
    found = attention([fine, slow], parts)
    assert [f["what"] for f in found] == ["app", "failures"]
    assert (found[0]["name"], found[1]["failures"], found[1]["at"]) == ("teams", 9, 2)


class Counting:
    def __init__(self):
        self.times = 0

    async def metrics(self, window, zone):
        self.times += 1
        await asyncio.sleep(0.01)
        return {"parts": [], "apps": [], "tools": [], "number": self.times}


def test_many_open_pages_are_worked_out_once():
    async def run():
        traces, hub = Counting(), LiveHub()
        dashboard = Dashboard(traces, hub, "Asia/Kolkata")
        with hub.connect("a") as page, hub.connect("b"):
            found = await asyncio.gather(*(dashboard.read("24h") for _ in range(50)))
            assert ({f["number"] for f in found}, found[0]["online"]) == ({1}, 2)
            await dashboard.read("7d")
            # News while it is being worked out: that result is not kept for the next one.
            dashboard.changed()
            assert await page.next(1) == (["activity"], [])
            reading = asyncio.create_task(dashboard.read("24h"))
            await asyncio.sleep(0)
            dashboard.changed()
            await reading
            return (await dashboard.read("24h"))["number"]

    assert asyncio.run(run()) == 4


def test_many_saved_requests_are_one_piece_of_news(monkeypatch):
    monkeypatch.setattr(writing, "TELL_AFTER", 0.05)
    told = []

    async def run():
        writer = TraceWriter(
            PretendTraces(), Langfuse(Settings(_env_file=None), bytes), lambda: told.append(1)
        )
        writer.open()
        for _ in range(5):
            writer.ended(finished(), [])
            await asyncio.sleep(0.002)
        await asyncio.sleep(0.2)
        assert len(told) == 1
        writer.ended(finished(), [])
        await asyncio.sleep(0.2)
        await writer.close()

    asyncio.run(run())
    assert len(told) == 2


def test_the_page_is_told_the_time_with_its_zone():
    found = asyncio.run(Dashboard(Counting(), LiveHub(), "Asia/Kolkata").read("1h"))
    assert abs(found["at"] - datetime.now(UTC)) < timedelta(seconds=5)
    assert (found["zone"], found["attention"]) == ("Asia/Kolkata", [])
