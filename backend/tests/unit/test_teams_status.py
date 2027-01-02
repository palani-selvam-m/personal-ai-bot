"""Whether Teams is connected, as the page shows it. Each page asks this when it opens."""

import asyncio
from contextlib import asynccontextmanager

from assistant.application.ports.arrivals import SignInEnded
from assistant.config import Settings
from assistant.container import build_container
from assistant.infrastructure.sources import teams_auth
from tests.unit.test_users import A, browser, uid


def make(tmp_path, monkeypatch, token=None):
    """A signed-in user with Teams connected. `token` is what Microsoft does when it is asked."""
    script = tmp_path / "index.js"
    script.write_text("")
    container = build_container(
        Settings(
            _env_file=None, data_dir=tmp_path, onboarding_enabled=True, teams_mcp_path=str(script)
        )
    )
    user = container.workspace(uid(container, A))
    user.mcp._teams._store.save("teams", {"refreshToken": "r"})
    asked, told = [], []

    @asynccontextmanager
    async def no_process(server):
        raise AssertionError("a Teams process was started")
        yield

    async def teams_token():
        asked.append(1)
        if token:
            raise token
        return "t", 0.0

    monkeypatch.setattr(user.mcp, "session", no_process)
    monkeypatch.setattr(user.mcp, "teams_token", teams_token)
    monkeypatch.setattr(user.teams, "_changed", lambda: told.append(1))
    monkeypatch.setattr(teams_auth, "CHECK_AFTER", 0)
    return container, user.teams, asked, told


def shown(teams, times=3):
    async def run():
        found = []
        for _ in range(times):
            found.append(await teams.connected())
            await asyncio.sleep(0.01)
        return found

    return asyncio.run(run())


def test_the_page_starts_no_teams_process(tmp_path, monkeypatch):
    container, _, asked, _ = make(tmp_path, monkeypatch)
    monkeypatch.setattr(teams_auth, "CHECK_AFTER", 60)
    client = browser(container)
    client.cookies.set("tl_session", container.sessions.create(uid(container, A)))
    items = {i["name"]: i["status"] for i in client.get("/api/connections").json()["items"]}
    assert items["teams"] == "connected"
    assert not asked


def test_microsoft_is_asked_only_now_and_then(tmp_path, monkeypatch):
    _, teams, asked, told = make(tmp_path, monkeypatch)
    assert shown(teams) == [True, True, True]
    assert (len(asked), told) == (1, [])


def test_an_ended_sign_in_is_shown_and_the_page_is_told(tmp_path, monkeypatch):
    _, teams, _, told = make(tmp_path, monkeypatch, SignInEnded("ended"))
    assert shown(teams) == [True, False, False]
    assert told == [1]


def test_microsoft_out_of_reach_does_not_look_like_signed_out(tmp_path, monkeypatch):
    _, teams, _, told = make(tmp_path, monkeypatch, ConnectionError("away"))
    assert shown(teams) == [True, True, True]
    assert told == []


def test_without_a_saved_sign_in_it_is_not_connected(tmp_path, monkeypatch):
    _, teams, asked, _ = make(tmp_path, monkeypatch)
    teams._mcp._teams._store.delete("teams")
    assert shown(teams) == [False, False, False]
    assert not asked
