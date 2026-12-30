import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime

from assistant.application import tracing
from assistant.application.ports.jobs import JobStorePort, SchedulerPort
from assistant.domain.entities.job import Ask, Chain, Colleague, Job, Notice, Poll
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import MAX_AT_ONCE
from assistant.domain.policies.jobs import MAX_RUNNING, check


@dataclass(frozen=True)
class Timing:
    every: int
    cron: list[str]
    until: datetime | None


@dataclass(frozen=True)
class Telling:
    """What the user left of a message to several people."""

    people: list[str]  # still ticked, by ID
    message: str
    sure: bool = False  # clicked once more, because they are many


class ManageJobs:
    """What the user does with prepared and running jobs, from the page."""

    def __init__(
        self,
        store: JobStorePort,
        scheduler: SchedulerPort,
        now: Callable[[], datetime],
        withdraw: Callable[[Job], Awaitable[None]] | None = None,
        tracer: tracing.Tracer | None = None,
    ) -> None:
        self._store = store
        self._scheduler = scheduler
        self._now = now
        self._withdraw = withdraw  # takes back a question that waits for another person
        self._tracer = tracer or tracing.Tracer()

    async def confirm(
        self,
        job_id: str,
        chat_ids: list[str] | None = None,
        direct: bool = False,
        timing: Timing | None = None,
        telling: Telling | None = None,
    ) -> Job:
        """Starts it. `chat_ids` are the people still ticked, for a job that asks people. `direct`
        skips those in between, for a question that would be passed on. `timing` is what the user
        changed on the card of a regular check, `telling` what they did on that of a message."""
        self._scheduler.require_ready()
        job = await self._get(job_id)
        if job.status != "waiting":
            return job
        if isinstance(job.details, Ask) and chat_ids is not None:
            people = [p for p in job.details.people if p.chat_id in chat_ids]
            job = replace(job, details=replace(job.details, people=people))
        if isinstance(job.details, Notice):
            job = replace(job, details=_told(job.details, telling, direct))
        if isinstance(job.details, Chain):
            straight = direct and not job.details.team  # a team is asked through its lead
            job = replace(job, details=replace(job.details, direct=straight))
        if isinstance(job.details, Poll) and timing:
            same = timing.cron == job.details.cron
            words = job.details.timing if same else ", ".join(timing.cron)
            job = replace(job, details=replace(job.details, **vars(timing), timing=words))
        check(job.details, self._now())
        if len(await self._store.running()) >= MAX_RUNNING:
            raise DomainError(f"{MAX_RUNNING} follow-ups are already running. Cancel one first.")
        with self._tracer.trace("approval", "start follow-up", cause=job.trace):
            if await self._store.claim(job):
                try:
                    await self._scheduler.start(job)
                except Exception as error:
                    await self._store.release(job_id)
                    raise DomainError(
                        f"It could not be started. Nothing was done. {error}"
                    ) from error
        return await self._get(job_id)

    async def dismiss(self, job_id: str) -> Job:
        if (await self._get(job_id)).status == "waiting":
            await self._store.close(job_id, "dismissed")
        return await self._get(job_id)

    async def cancel(self, job_id: str) -> Job:
        job = await self._get(job_id)
        # From here on nothing more is sent, even if the scheduler cannot be told.
        if job.status == "running" and await self._store.close(job_id, "cancelled"):
            self._tracer.event("approval", "stop follow-up", cause=job.trace)
            await self._scheduler.cancel(job)
            if isinstance(job.details, Colleague | Chain | Notice) and self._withdraw:
                try:
                    await self._withdraw(job)
                except Exception as error:  # it then ends by itself, and its answer goes nowhere
                    logging.getLogger("assistant").warning("Withdrawing a question: %s", error)
        return await self._get(job_id)

    async def _get(self, job_id: str) -> Job:
        found = await self._store.get([job_id])
        if not found:
            raise DomainError("That follow-up no longer exists.")
        return found[0]


def _told(notice: Notice, telling: Telling | None, direct: bool) -> Notice:
    if telling:
        people = [p for p in notice.people if p.user_id in telling.people]
        notice = replace(notice, people=people, message=telling.message.strip())
    if len(notice.people) > MAX_AT_ONCE and not (telling and telling.sure):
        raise DomainError(f"This goes to {len(notice.people)} people. Confirm that once more.")
    return replace(notice, direct=direct)
