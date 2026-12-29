"""Signed-in users have their own memory, chats, approvals and follow-ups."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from assistant.application.use_cases.run_jobs import RunEveryonesJobs
from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.errors import DomainError
from assistant.interfaces.http.app import create_app

A, B = "a@example.com", "b@example.com"
NOW = datetime(2026, 12, 29, tzinfo=UTC)
OWNED = ("memories", "conversations", "actions", "jobs")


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
    owners = [getattr(container.workspace(email), name)._owner for email in (A, B)]
    assert owners == [A, B]
    assert getattr(make(tmp_path, onboarding=False).shared_workspace(), name)._owner == "local"


@pytest.mark.parametrize("name", OWNED)
def test_the_routes_use_the_signed_in_user(tmp_path, name):
    class Store:
        configured = True

        async def all(self):
            return []

        async def recent(self):
            return []

    container = make(tmp_path)
    setattr(container.workspace(A), name, Store())
    client = browser(container)
    assert client.get(f"/api/{name}").status_code == 401
    client.cookies.set("tl_session", container.sessions.create(A))
    assert client.get(f"/api/{name}").json()["configured"] is True
    client.cookies.set("tl_session", container.sessions.create(B))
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
            return {"1": A, "2": B, "3": "local"}.get(job_id)

    class Jobs:
        def __init__(self):
            self.ran = []

        async def step(self, job_id, now):
            self.ran.append(job_id)
            return now

        async def run_schedule(self, job_id, now):
            self.ran.append(job_id)

    container = make(tmp_path)
    everyone = [container, container.workspace(A), container.workspace(B)]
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
    assert container.jobs_of("local") is container.run_jobs
    assert container.jobs_of(A) is None


def test_teams_is_refused_in_the_background_to_anyone_but_its_owner(tmp_path):
    script = tmp_path / "index.js"
    script.write_text("")
    container = make(tmp_path, teams_mcp_path=str(script))
    container.records.save("teams_owner", {"email": A})

    async def send_as(email):
        async with container.workspace(email).run_jobs._messenger.open():
            pass

    with pytest.raises(DomainError, match="not connected by this user"):
        asyncio.run(send_as(B))
    assert container.workspace(A).mcp.client("teams")
    container.release_teams()
    with pytest.raises(DomainError, match="not connected by this user"):
        container.workspace(A).mcp.client("teams")


def test_a_user_is_set_up_once_even_for_requests_at_the_same_time(tmp_path):
    container = make(tmp_path)
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(container.workspace, [A] * 8))
    assert all(user is found[0] for user in found)
