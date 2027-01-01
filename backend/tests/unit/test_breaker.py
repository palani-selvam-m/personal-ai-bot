"""Bots stop answering each other when it keeps failing or somebody says so, and nothing is lost."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from assistant.application.breaker import FAILURES, PAUSE, STOPPED, WITHIN, Breaker
from assistant.infrastructure.live.hub import LiveHub
from assistant.infrastructure.security.token_store import TokenStore
from tests.unit.company import ELI, KUMARESAN
from tests.unit.test_app import TUNNEL
from tests.unit.test_requests import Company


class Clock:
    def __init__(self):
        self.now = datetime(2027, 1, 1, 10, tzinfo=UTC)

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


def broken(clock, **more):
    breaker = Breaker(now=clock, **more)
    for _ in range(FAILURES):
        assert breaker.may_try()
        breaker.failed()
    return breaker


def test_it_stops_after_several_failures_in_a_row_and_tells_the_pages_once(clock):
    told = []
    breaker = broken(clock, tell=lambda: told.append(1))
    assert not breaker.may_try() and told == [1]
    assert breaker.state().until == clock.now + PAUSE
    breaker.failed()  # it began before the stop
    assert breaker.state().until == clock.now + PAUSE and told == [1]


def test_a_success_or_a_long_time_between_them_counts_anew(clock):
    breaker = Breaker(now=clock)
    for _ in range(3 * FAILURES):
        breaker.failed()
        breaker.worked()
    for _ in range(3 * FAILURES):
        breaker.failed()
        clock.now += WITHIN
    assert breaker.may_try() and not breaker.state().paused


def test_after_the_pause_one_is_tried_and_decides_for_the_others(clock):
    breaker = broken(clock)
    clock.now += PAUSE
    assert breaker.may_try() and not breaker.may_try()
    breaker.failed()
    assert not breaker.may_try() and breaker.state().until == clock.now + PAUSE
    clock.now += PAUSE
    assert breaker.may_try()
    breaker.gave_up()  # stopped before it showed anything, so the next one is tried
    assert breaker.may_try()
    breaker.worked()
    assert breaker.may_try() and breaker.may_try() and not breaker.state().paused


def test_a_stop_by_hand_survives_a_restart_and_ends_only_by_hand(clock, tmp_path):
    store = TokenStore(tmp_path)
    Breaker(store, now=clock).stop()
    clock.now += timedelta(days=30)
    again = Breaker(store, now=clock)
    state = again.state()
    assert (state.paused, state.by_hand, state.until) == (True, True, None)
    again.go_on()
    assert not Breaker(store, now=clock).state().paused


def test_everyone_hears_of_it():
    async def test():
        hub = LiveHub()
        with hub.connect("a") as one, hub.connect("b") as other:
            hub.everyone("bots")
            assert [await page.next(1) for page in (one, other)] == [(["bots"], [])] * 2

    asyncio.run(test())


@pytest.fixture
def company(tmp_path):
    company = Company(tmp_path)
    company.container.orchestrator._breaker = company.container.breaker  # as in the app
    return company


def test_while_stopped_no_ai_is_used_and_the_question_goes_to_the_person(company):
    company.bots.fails = {ELI: [ConnectionError("away")] * FAILURES}
    for _ in range(FAILURES):
        company.ask(KUMARESAN, "Is the banner approved?", "Eli")
    assert len(company.bots.asked) == FAILURES
    asked = company.ask(KUMARESAN, "Is the banner approved?", "Eli")
    assert len(company.bots.asked) == FAILURES  # nobody was asked again
    assert [job.title for job in asked.jobs] == ["Ask Eli Thomas"]
    assert STOPPED in " ".join(asked.warnings)
    company.container.breaker.go_on()
    assert "eli@x.com says" in company.ask(KUMARESAN, "Late?", "Eli").said[0].text


def test_everyone_signed_in_sees_it_and_only_from_the_page(company):
    page = company.browser(ELI)
    assert page.get("/api/requests/bots").json()["paused"] is False
    company.container.breaker.stop()
    seen = page.get("/api/requests/bots").json()
    assert seen == {"paused": True, "by_hand": True, "until": None, "failures": 0}
    assert page.get("/api/requests/bots", headers=TUNNEL).status_code == 403
    assert company.browser().get("/api/requests/bots").status_code == 401
    # Without ADMIN_EMAILS nobody may switch it.
    assert page.put("/api/activity/bots", json={"paused": False}).status_code == 403
    assert company.container.breaker.stopped_by_hand()
