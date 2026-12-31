"""What reaches a user's open pages, and nobody else's."""

import asyncio
import signal
from dataclasses import replace
from threading import Thread
from types import SimpleNamespace

import pytest

from assistant.application.ports.live import RunPart
from assistant.container import build_container
from assistant.domain.entities.answer import TextDelta
from assistant.infrastructure.live import hub as hub_module
from assistant.infrastructure.live.hub import LiveHub
from assistant.infrastructure.sources.teams_auth import TeamsAuth
from assistant.interfaces.http.routes import events
from assistant.interfaces.http.stopping import when_told_to_stop
from tests.unit.test_app import TUNNEL, client, empty_settings
from tests.unit.test_users import A, browser, make, uid


def test_only_the_user_it_is_about_hears_of_a_change_and_only_once():
    async def test():
        hub = LiveHub()
        with hub.connect("a") as first, hub.connect("a") as second, hub.connect("b") as other:
            for _ in range(5):
                hub.changed("a", "jobs")
            hub.changed("a", "chats")
            hub.run("a", RunPart("1", TextDelta("Hi")))
            for page in (first, second):
                assert await page.next(1) == (["jobs", "chats"], [RunPart("1", TextDelta("Hi"))])
            assert await other.next(0.01) == ([], [])
            assert await first.next(0.01) == ([], [])  # told already
        assert hub._open == {}
        hub.changed("a", "jobs")  # nobody is there

    asyncio.run(test())


def test_a_change_from_another_thread_wakes_the_page():
    async def test():
        hub = LiveHub()
        with hub.connect("a") as page:
            thread = Thread(target=hub.changed, args=("a", "connections"))
            thread.start()
            assert await page.next(2) == (["connections"], [])
            thread.join()

    asyncio.run(test())


def test_a_page_that_is_too_slow_has_to_come_back(monkeypatch):
    monkeypatch.setattr(hub_module, "MAX_WAITING", 3)

    async def test():
        hub = LiveHub()
        with hub.connect("a") as page:
            for _ in range(4):
                hub.run("a", RunPart("1", TextDelta("x")))
            assert await page.next(1) is None

    asyncio.run(test())


def test_when_the_app_stops_every_page_is_let_go():
    async def test():
        hub = LiveHub()
        with hub.connect("a") as first, hub.connect("b") as second:
            with when_told_to_stop(hub.close):
                handler = signal.getsignal(signal.SIGINT)
                handler(signal.SIGINT, None)
                assert passed_on == [signal.SIGINT]  # to the web server
            assert signal.getsignal(signal.SIGINT) is not handler
            assert await first.next(1) is None and await second.next(1) is None
            with hub.connect("a") as late:
                assert await late.next(1) is None

    passed_on = []
    before = signal.signal(signal.SIGINT, lambda kind, _: passed_on.append(kind))
    try:
        asyncio.run(test())
    finally:
        signal.signal(signal.SIGINT, before)


def test_visitors_and_people_who_are_not_signed_in_hear_nothing(tmp_path):
    assert client(tmp_path).get("/api/events", headers=TUNNEL).status_code == 403
    elsewhere = {"origin": "https://evil.example"}
    assert client(tmp_path).get("/api/events", headers=elsewhere).status_code == 403
    assert browser(make(tmp_path)).get("/api/events").status_code == 401


def test_the_page_is_told_what_changed_and_let_go_once_the_sign_in_has_ended(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(events, "CHECK_EVERY", 0.05)
    monkeypatch.setattr(events, "ALIVE_EVERY", 0.02)
    container = make(tmp_path)
    user = container.workspace(uid(container, A))
    cookies = {"tl_session": container.sessions.create(user.identity.id)}
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(container=container)), cookies=cookies
    )

    async def test():
        parts = events.events(request, user)
        ready = await anext(parts)
        assert (ready.event, ready.data) == ("ready", {"runs": []})
        container.live.changed(user.identity.id, "requests")
        news = await anext(parts)
        assert (news.event, news.data) == ("changed", {"topic": "requests"})
        container.vault.end(user.identity.id, active=False)
        async with asyncio.timeout(2):
            assert {part.event async for part in parts} == {"alive"}
        assert container.live._open == {}

    asyncio.run(test())


@pytest.mark.parametrize("onboarding", [True, False])
def test_every_store_tells_the_pages_of_its_own_user(tmp_path, onboarding):
    container = make(tmp_path, onboarding=onboarding)
    user = container.workspace(uid(container, A)) if onboarding else container.shared_workspace()
    for store in (user.memories, user.conversations, user.actions, user.changes, user.jobs):
        assert store._live is container.live and store._user_id == user.identity.id
    assert container.request_store._live is container.live


def test_a_teams_sign_in_that_moves_on_is_told():
    told = []
    auth = TeamsAuth(None, changed=lambda: told.append(auth.login["state"]))
    auth.login = {**auth.login, "state": "pending"}
    auth._fail("The code expired.")
    assert told == ["pending", "failed"]


def test_the_command_line_has_nobody_to_tell(tmp_path):
    container = build_container(empty_settings(tmp_path))
    replace(container).live.changed("a", "jobs")
