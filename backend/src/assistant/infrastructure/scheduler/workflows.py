"""What Temporal runs. It holds only a job's ID and when to wake it, never names or texts.

Temporal replays this code after a restart, so it must stay free of clocks, network and files.
"""

from datetime import datetime, timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

ONCE = RetryPolicy(maximum_attempts=1)
STEP_LIMIT = timedelta(minutes=10)
AFTER_PROBLEM = timedelta(minutes=2)


@workflow.defn(name="follow-job")
class FollowJob:
    """Runs the job's step again and again, whenever the step asks for it, until it is over.
    It can be woken before, for example because it was given another end."""

    def __init__(self) -> None:
        self._woken = False

    @workflow.signal
    def wake(self) -> None:
        self._woken = True

    @workflow.run
    async def run(self, job_id: str) -> None:
        while not workflow.info().is_continue_as_new_suggested():
            self._woken = False  # whoever wakes it from here on may have changed what is read next
            try:
                # Never retried as it is: the next round looks at the time and the records anew.
                next_at: str | None = await workflow.execute_activity(
                    "step-job",
                    job_id,
                    result_type=str | None,
                    retry_policy=ONCE,
                    start_to_close_timeout=STEP_LIMIT,
                )
            except ActivityError:  # the app was stopped halfway, or the database is away
                pause = AFTER_PROBLEM
            else:
                if next_at is None:
                    return
                pause = datetime.fromisoformat(next_at) - workflow.now()
            try:
                await workflow.wait_condition(
                    lambda: self._woken, timeout=max(pause.total_seconds(), 1)
                )
            except TimeoutError:
                pass
        workflow.continue_as_new(job_id)


@workflow.defn(name="run-schedule")
class RunSchedule:
    """One run of a weekly job. Temporal's schedule starts it."""

    @workflow.run
    async def run(self, job_id: str) -> None:
        await workflow.execute_activity(
            "run-schedule",
            job_id,
            retry_policy=RetryPolicy(maximum_attempts=2, initial_interval=AFTER_PROBLEM),
            start_to_close_timeout=timedelta(minutes=15),
        )
