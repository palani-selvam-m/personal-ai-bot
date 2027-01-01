"""Uses real Temporal servers on this computer. The first run downloads them."""

import asyncio
import tempfile
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from temporalio import activity
from temporalio.service import RPCError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from assistant.config import Settings
from assistant.domain.entities.job import Job, Schedule, Watch
from assistant.domain.errors import DomainError
from assistant.infrastructure.scheduler import runtime
from assistant.infrastructure.scheduler.runtime import QUEUE, Scheduler
from assistant.infrastructure.scheduler.workflows import FollowJob

DOWNLOADS = Path(tempfile.gettempdir()) / "tl-agent-test-temporal"


def test_a_job_of_five_days_is_woken_up_when_it_asks():
    seen = []

    @activity.defn(name="step-job")
    async def step(job_id: str) -> str | None:
        now = activity.info().started_time
        seen.append(now)
        if len(seen) == 2:
            raise ConnectionError("the database is away")
        return (now + timedelta(hours=30)).isoformat() if len(seen) < 6 else None

    async def test():
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client, task_queue=QUEUE, workflows=[FollowJob], activities=[step]
            ):
                await env.client.execute_workflow(
                    FollowJob.run, "job", id="job", task_queue=QUEUE
                )
        waits = [round((b - a) / timedelta(hours=1)) for a, b in zip(seen, seen[1:], strict=False)]
        assert waits == [30, 0, 30, 30, 30]  # after the failure it soon tried again

    asyncio.run(test())


def test_a_job_that_was_given_another_end_is_looked_at_at_once():
    seen = []

    @activity.defn(name="step-job")
    async def step(job_id: str) -> str | None:
        seen.append(activity.info().started_time)
        far = seen[-1] + timedelta(days=5)
        return far.isoformat() if len(seen) == 1 else None

    async def test():
        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client, task_queue=QUEUE, workflows=[FollowJob], activities=[step]
            ):
                job = await env.client.start_workflow(
                    FollowJob.run, "job", id="job", task_queue=QUEUE
                )
                await until(lambda: seen)
                await job.signal(FollowJob.wake)
                await job.result()
        first, second = seen
        assert second - first < timedelta(hours=1)

    asyncio.run(test())


class Steps:
    """Counts the wake-ups of each job. A job is due again every second."""

    def __init__(self):
        self.woken, self.runs = [], []

    async def step(self, job_id, now):
        self.woken.append(job_id)
        return now + timedelta(seconds=1)

    async def run_schedule(self, job_id, now):
        self.runs.append(job_id)


class Store:
    configured = True

    def __init__(self, *jobs):
        self.jobs = list(jobs)

    async def running(self):
        return self.jobs


async def until(check):
    async with asyncio.timeout(40):
        while not check():
            await asyncio.sleep(0.1)


@pytest.fixture
def scheduler(tmp_path, monkeypatch):
    start_local = WorkflowEnvironment.start_local
    DOWNLOADS.mkdir(exist_ok=True)

    async def cached(**options):
        return await start_local(**{**options, "download_dest_dir": str(DOWNLOADS)})

    monkeypatch.setattr(runtime.WorkflowEnvironment, "start_local", cached)
    settings = Settings(_env_file=None, data_dir=tmp_path, temporal_port=7241)
    return lambda steps, *jobs: Scheduler(settings, Store(*jobs), steps)


ZONE = ZoneInfo("Asia/Kolkata")
FOREVER = datetime(2099, 1, 1, tzinfo=ZONE)
WATCH = Job("Watch", Watch("Task", "T-1", "", "", "", [], FOREVER), id="w1", status="running")
WEEKLY = Job("Weekly", Schedule("Overdue?", ["mon", "thu"], "10:30"), id="s1", status="running")


def test_jobs_survive_a_restart_and_can_be_cancelled(scheduler):
    async def test():
        first = Steps()
        app = scheduler(first)
        with pytest.raises(DomainError, match="starting"):
            app.require_ready()
        app.open()
        await until(lambda: not app.problem)
        await app.start(WATCH)
        await app.start(WATCH)  # does no harm
        await until(lambda: len(first.woken) >= 2)
        link = app.link(WATCH)
        assert link == "/api/temporal/namespaces/default/workflows/job-w1"
        assert app.ui == "http://127.0.0.1:8241"  # this computer only
        assert "/api/temporal/" in httpx.get(app.ui + link).text
        await app.close()
        assert app.link(WATCH) == ""
        with pytest.raises(DomainError):
            app.require_ready()

        # Temporal itself remembers the job: the store does not list it here.
        second = Steps()
        app = scheduler(second)
        app.open()
        await until(lambda: "w1" in second.woken)
        await app.cancel(WATCH)
        await asyncio.sleep(1.5)
        count = len(second.woken)
        await asyncio.sleep(2)
        assert len(second.woken) == count
        await app.close()

        # The store remembers one that Temporal lost.
        third = Steps()
        app = scheduler(third, replace(WATCH, id="w2"))
        app.open()
        await until(lambda: "w2" in third.woken)
        await app.close()

    asyncio.run(test())


def test_a_weekly_job_runs_in_the_users_time_zone(scheduler):
    async def test():
        steps = Steps()
        app = scheduler(steps, WEEKLY)
        app.open()
        await until(lambda: not app.problem)
        handle = app._client.get_schedule_handle("job-s1")
        times = (await handle.describe()).info.next_action_times[:4]
        local = [t.astimezone(ZONE) for t in times]
        assert {(t.weekday(), t.hour, t.minute) for t in local} == {(0, 10, 30), (3, 10, 30)}
        await handle.trigger()
        await until(lambda: steps.runs == ["s1"])
        await app.cancel(WEEKLY)
        await app.cancel(WEEKLY)  # already gone
        with pytest.raises(RPCError):
            await handle.describe()
        await app.close()

    asyncio.run(test())
