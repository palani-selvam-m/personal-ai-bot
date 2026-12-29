"""Signed-in users have their own memory, chats, approvals and follow-ups."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from assistant.application.use_cases.run_jobs import RunEveryonesJobs
from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.entities.identity import LOCAL_USER
from assistant.interfaces.http.app import create_app

A, B = "a@example.com", "b@example.com"
NOW = datetime(2026, 12, 29, tzinfo=UTC)
OWNED = ("memories", "conversations", "actions", "jobs")


def uid(container, email):
    return container.vault.join(email)


def make(tmp_path, onboarding=True, **values):
    settings = Settings(
        _env_file=None, data_dir=tmp_path, onboarding_enabled=onboarding, **values
    )
    return build_container(settings)


def browser(container):
    return TestClient(create_app(container), base_url="http://localhost", client=("127.0.0.1", 1))


@pytest.mark.parametrize("name", OWNED)
def test_each_user_has_their_own(tmp_path, name):
    container = make(tmp_path)
    owners = [getattr(container.workspace(uid(container, e)), name)._user_id for e in (A, B)]
    assert owners == [uid(container, A), uid(container, B)]
    single = make(tmp_path, onboarding=False).shared_workspace()
    assert getattr(single, name)._user_id == LOCAL_USER


@pytest.mark.parametrize("name", OWNED)
def test_the_routes_use_the_signed_in_user(tmp_path, name):
    class Store:
        configured = True

        async def all(self):
            return []

        async def recent(self):
            return []

    container = make(tmp_path)
    setattr(container.workspace(uid(container, A)), name, Store())
    client = browser(container)
    assert client.get(f"/api/{name}").status_code == 401
    client.cookies.set("tl_session", container.sessions.create(uid(container, A)))
    assert client.get(f"/api/{name}").json()["configured"] is True
    client.cookies.set("tl_session", container.sessions.create(uid(container, B)))
    assert client.get(f"/api/{name}").json()["configured"] is False


@pytest.mark.parametrize(
    "path",
    [
        "/api/actions/confirm",
        "/api/actions/dismiss",
        "/api/jobs/00000000-0000-0000-0000-000000000000/confirm",
        "/api/jobs/seen",
        "/api/memories",
        "/api/ask/stream",
    ],
)
def test_nothing_can_be_done_without_signing_in(tmp_path, path):
    assert browser(make(tmp_path)).post(path, json={}).status_code == 401


def test_a_job_runs_as_the_user_who_started_it(tmp_path):
    class Registry:
        async def owner(self, job_id):
            return {"1": uid(container, A), "2": uid(container, B), "3": LOCAL_USER}.get(job_id)

    class Jobs:
        def __init__(self):
            self.ran = []

        async def step(self, job_id, now):
            self.ran.append(job_id)
            return now

        async def run_schedule(self, job_id, now):
            self.ran.append(job_id)

    container = make(tmp_path)
    everyone = [container, *(container.workspace(uid(container, e)) for e in (A, B))]
    for user in everyone:
        user.run_jobs = Jobs()
    jobs = RunEveryonesJobs(Registry(), container.jobs_of)

    async def test():
        assert await jobs.step("1", NOW) == NOW
        await jobs.run_schedule("2", NOW)
        assert await jobs.step("3", NOW) is None  # started while sign-in was off
        assert await jobs.step("4", NOW) is None

    asyncio.run(test())
    assert [user.run_jobs.ran for user in everyone] == [[], ["1"], ["2"]]


def test_without_sign_in_only_the_single_users_jobs_run(tmp_path):
    container = make(tmp_path, onboarding=False)
    assert asyncio.run(container.jobs_of(LOCAL_USER)) is container.run_jobs
    assert asyncio.run(container.jobs_of(uid(container, A))) is None


def test_each_user_has_a_teams_sign_in_of_their_own(tmp_path):
    script = tmp_path / "index.js"
    script.write_text("")
    container = make(tmp_path, teams_mcp_path=str(script))

    def folder(email):
        mcp = container.workspace(uid(container, email)).mcp
        environment = mcp.client("teams").connections["teams"]["env"]
        assert environment["APPDATA"] == environment["HOME"]
        return Path(environment["APPDATA"])

    assert folder(A) != folder(B)
    assert folder(A).is_relative_to(tmp_path) and "@" not in str(folder(A).name)
    container.workspace(uid(container, A)).mcp._teams._store.save("teams", {"refresh": "r"})
    signed_in = [container.workspace(uid(container, e)).mcp.teams_signed_in for e in (A, B)]
    assert signed_in == [True, False]
    assert "env" not in container.mcp.client("teams").connections["teams"]  # the single user's


def test_a_user_is_set_up_once_even_for_requests_at_the_same_time(tmp_path):
    container = make(tmp_path)
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(container.workspace, [uid(container, A)] * 8))
    assert all(user is found[0] for user in found)
