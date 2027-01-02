"""Temporal inside the app: the local server, the worker, and starting and stopping jobs.

The local server is Temporal's development server, which keeps its state in one file. That fits
one computer. With TEMPORAL_ADDRESS set, a real server is used instead.
"""

import asyncio
import logging
import socket
from datetime import timedelta

from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleCalendarSpec,
    ScheduleOverlapPolicy,
    SchedulePolicy,
    ScheduleRange,
    ScheduleSpec,
)
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.service import RPCError, RPCStatusCode
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from assistant.application.ports.jobs import JobRegistryPort
from assistant.application.use_cases.run_jobs import RunEveryonesJobs
from assistant.config import Settings
from assistant.domain.entities.job import Job
from assistant.domain.entities.job import Schedule as Weekly
from assistant.domain.errors import DomainError
from assistant.infrastructure.scheduler.activities import Activities
from assistant.infrastructure.scheduler.workflows import FollowJob, RunSchedule

QUEUE = "assistant"
RETRY = 60  # seconds
UI_ABOVE = 1000  # the port of Temporal's own page, counted from the server's
UI_PATH = "/api/temporal"  # where routes/temporal.py shows it
IDENTITY = "assistant"  # otherwise that page shows the name of this computer
MISSED_BY = timedelta(hours=12)  # a run missed for longer than this is left out
TEMPORAL_DAYS = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
log = logging.getLogger("assistant")


class Scheduler:
    def __init__(self, settings: Settings, store: JobRegistryPort, jobs: RunEveryonesJobs) -> None:
        self._settings = settings
        self._store = store
        self._activities = Activities(jobs)
        self._task: asyncio.Task | None = None
        self._client: Client | None = None
        self.problem = "Follow-ups are starting up. Try again in a moment."
        self.ui = ""  # the address of Temporal's own page, while it runs. Never give it out

    def open(self) -> None:
        """Starts in the background, so that the app is usable at once and without it too."""
        if self._store.configured:
            self._task = asyncio.create_task(self._run())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    def require_ready(self) -> None:
        if self._client is None:
            raise DomainError(self.problem)

    def link(self, job: Job) -> str:
        """Where Temporal's own page shows the job, on our address, or ""."""
        if not self.ui or job.status != "running":
            return ""
        kind = "schedules" if isinstance(job.details, Weekly) else "workflows"
        return f"{UI_PATH}/namespaces/default/{kind}/{_id(job)}"

    async def start(self, job: Job) -> None:
        self.require_ready()
        if isinstance(job.details, Weekly):
            await self._start_schedule(job)
            return
        await self._client.start_workflow(
            FollowJob.run,
            job.id,
            id=_id(job),
            task_queue=QUEUE,
            id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
            id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
        )

    async def _start_schedule(self, job: Job) -> None:
        hour, minute = (int(part) for part in job.details.time.split(":"))
        times = ScheduleCalendarSpec(
            day_of_week=[ScheduleRange(TEMPORAL_DAYS[day]) for day in job.details.days],
            hour=[ScheduleRange(hour)],
            minute=[ScheduleRange(minute)],
        )
        schedule = Schedule(
            action=ScheduleActionStartWorkflow(
                RunSchedule.run, job.id, id=f"{_id(job)}-run", task_queue=QUEUE
            ),
            spec=ScheduleSpec(calendars=[times], time_zone_name=self._settings.timezone),
            policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP, catchup_window=MISSED_BY),
        )
        try:
            await self._client.create_schedule(_id(job), schedule)
        except ScheduleAlreadyRunningError:
            pass

    async def cancel(self, job: Job) -> None:
        """The job is already marked as cancelled, so failing here only leaves an idle timer."""
        try:
            self.require_ready()
            if isinstance(job.details, Weekly):
                await self._client.get_schedule_handle(_id(job)).delete()
            else:
                await self._client.get_workflow_handle(_id(job)).cancel()
        except (DomainError, RPCError) as error:
            if not isinstance(error, RPCError) or error.status != RPCStatusCode.NOT_FOUND:
                log.warning("Cancelling %s in Temporal: %s", job.id, error)

    async def wake(self, job: Job) -> None:
        try:
            self.require_ready()
            await self._client.get_workflow_handle(_id(job)).signal(FollowJob.wake)
        except (DomainError, RPCError) as error:
            log.warning("Waking %s in Temporal: %s", job.id, type(error).__name__)

    async def _run(self) -> None:
        while True:
            try:
                await self._work()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.problem = f"Follow-ups are temporarily unavailable. {error}"
                log.exception("Follow-ups stopped, trying again in %s seconds", RETRY)
            finally:
                self._client = None
            await asyncio.sleep(RETRY)

    async def _work(self) -> None:
        client, server = await self._connect()
        try:
            worker = Worker(
                client,
                task_queue=QUEUE,
                workflows=[FollowJob, RunSchedule],
                activities=[self._activities.step, self._activities.run_schedule],
                max_concurrent_activities=5,
            )
            async with worker:
                self._client = client
                await self._resume()
                self.problem = ""
                while True:  # notices if the server goes away
                    await asyncio.sleep(RETRY)
                    await client.service_client.check_health()
        finally:
            self._client = None
            self.ui = ""
            if server:
                try:
                    await server.shutdown()
                except Exception as error:  # Ctrl+C may have stopped it already
                    log.info("Stopping Temporal: %s", error)

    async def _connect(self) -> tuple[Client, WorkflowEnvironment | None]:
        if self._settings.temporal_address:
            return await Client.connect(self._settings.temporal_address, identity=IDENTITY), None
        port = self._settings.temporal_port
        try:  # one left behind when the app was killed
            return await Client.connect(f"127.0.0.1:{port}", identity=IDENTITY), None
        except RuntimeError:
            pass
        folder = self._settings.data_dir / "temporal"
        folder.mkdir(parents=True, exist_ok=True)
        # Only for looking, so a port in use must not keep the jobs from running.
        ui_port = port + UI_ABOVE
        with_ui = _is_free(ui_port)
        server = await WorkflowEnvironment.start_local(
            port=port,
            identity=IDENTITY,
            ui=with_ui,
            ui_port=ui_port if with_ui else None,
            download_dest_dir=str(folder),
            dev_server_database_filename=str(folder / "temporal.db"),
            dev_server_log_level="error",
            dev_server_extra_args=["--ui-public-path", UI_PATH, "--ui-disable-news-fetch"]
            if with_ui
            else [],
        )
        self.ui = f"http://127.0.0.1:{ui_port}" if with_ui else ""
        return server.client, server

    async def _resume(self) -> None:
        """Temporal remembers its jobs. This also brings back any it lost, for example because
        its file was deleted. It is safe because the stored messages show what was already sent."""
        for job in await self._store.running():
            await self.start(job)


def _is_free(port: int) -> bool:
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _id(job: Job) -> str:
    return f"job-{job.id}"
