import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime

from assistant.application import tracing
from assistant.application.ports.jobs import JobStorePort, SchedulerPort
from assistant.domain.entities.job import Ask, Chain, Colleague, Details, Job, Notice, Poll
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import MAX_AT_ONCE
from assistant.domain.policies.jobs import (
    MAX_RUNNING,
    after,
    again,
    check,
    check_change,
    check_wait,
    end_of,
    ending,
)


@dataclass(frozen=True)
class Timing:
    every: int
    cron: list[str]
    until: datetime | None


@dataclass(frozen=True)
class GiveUp:
    """When to stop waiting: so many hours from the click, or at a time."""

    hours: int = 0
    until: datetime | None = None

    def at(self, now: datetime) -> datetime:
        if self.until:
            return self.until.astimezone(now.tzinfo)
        if self.hours <= 0:
            raise DomainError("Say how long to wait.")
        return after(self.hours, now)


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
        give_up: GiveUp | None = None,
    ) -> Job:
        """Starts it. `chat_ids` are the people still ticked, for a job that asks people. `direct`
        skips those in between, for a question that would be passed on. `timing` is what the user
        changed on the card of a regular check, `telling` what they did on that of a message, and
        `give_up` how long it waits, if they chose that."""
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
        now = self._now()
        job = replace(job, details=_from_the_click(job.details, give_up, now))
        check(job.details, now)
        if len(await self._store.running()) >= MAX_RUNNING:
            raise DomainError(
                f"You have {MAX_RUNNING} follow-ups running. Stop one to start another."
            )
        with self._tracer.trace("approval", "start follow-up", cause=job.trace):
            if await self._store.claim(job):
                try:
                    await self._scheduler.start(job)
                except Exception as error:
                    await self._store.release(job_id)
                    raise DomainError(
                        f"Couldn't start this. Nothing was sent or changed. {error}"
                    ) from error
        return await self._get(job_id)

    async def change(self, job_id: str, give_up: GiveUp) -> Job:
        """Gives a running one more or less time. Whoever is asked sees the new end as well: the
        next look takes it there, and that is brought forward."""
        job, now = await self._get(job_id), self._now()
        if job.status != "running":
            raise DomainError("This task is no longer running.")
        end = give_up.at(now)
        check_change(job.details, end, job.decided_at or now, now)
        details = ending(job.details, end, 0 if give_up.until else give_up.hours)
        if not await self._store.change(job_id, details):
            raise DomainError("This task is no longer running.")
        self._tracer.event("approval", "change follow-up", cause=job.trace)
        await self._scheduler.wake(job)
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

    async def again(self, job_id: str) -> Job:
        """Prepares the same question for those who did not answer. Nothing is sent: the new card
        waits for the user's click. Asked twice, it gives the one that waits already."""
        job = await self._get(job_id)
        new = again(job, self._now())
        for other in await self._store.recent():
            if other.status == "waiting" and _alike(other.details, new.details):
                return other
        with self._tracer.trace("approval", "ask again", cause=job.trace):
            (added,) = await self._store.add([new], job.conversation_id or None)
        await self._store.seen([job_id])
        return added

    async def _get(self, job_id: str) -> Job:
        found = await self._store.get([job_id])
        if not found:
            raise DomainError("This follow-up no longer exists.")
        return found[0]


def _alike(one: Details, other: Details) -> bool:
    """Apart from when they end, which moves with every click."""
    return type(one) is type(other) and replace(one, deadline=other.deadline) == other


def _from_the_click(details: Details, give_up: GiveUp | None, now: datetime) -> Details:
    """A card can lie there for a day, so a length of time only begins when it is confirmed."""
    if give_up:
        if end_of(details) is None:
            raise DomainError("The end time can't be changed for this task.")
        end = give_up.at(now)
        check_wait(end, now)
        return ending(details, end, 0 if give_up.until else give_up.hours)
    if hours := getattr(details, "hours", 0):
        return ending(details, after(hours, now), hours)
    return details


def _told(notice: Notice, telling: Telling | None, direct: bool) -> Notice:
    if telling:
        people = [p for p in notice.people if p.user_id in telling.people]
        notice = replace(notice, people=people, message=telling.message.strip())
    if len(notice.people) > MAX_AT_ONCE and not (telling and telling.sure):
        raise DomainError(f"This will be sent to {len(notice.people)} people. Please confirm.")
    return replace(notice, direct=direct)
