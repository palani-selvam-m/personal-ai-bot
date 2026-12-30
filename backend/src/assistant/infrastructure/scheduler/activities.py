import logging
from collections.abc import Awaitable

from temporalio import activity
from temporalio.exceptions import ApplicationError

from assistant.application.use_cases.run_jobs import RunEveryonesJobs


async def _quietly[T](work: Awaitable[T]) -> T:
    """Temporal keeps and shows errors to everyone, so it gets only their kind."""
    try:
        return await work
    except Exception as error:
        logging.getLogger("assistant").exception("A job's step failed")
        raise ApplicationError(type(error).__name__) from None


class Activities:
    """Where Temporal hands over to the app. The time is that of the start, never of the plan."""

    def __init__(self, jobs: RunEveryonesJobs) -> None:
        self._jobs = jobs

    @activity.defn(name="step-job")
    async def step(self, job_id: str) -> str | None:
        next_at = await _quietly(self._jobs.step(job_id, activity.info().started_time))
        return next_at and next_at.isoformat()

    @activity.defn(name="run-schedule")
    async def run_schedule(self, job_id: str) -> None:
        await _quietly(self._jobs.run_schedule(job_id, activity.info().started_time))
