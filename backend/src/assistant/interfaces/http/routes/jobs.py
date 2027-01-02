from dataclasses import asdict, replace
from datetime import datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime, BaseModel, Field

from assistant.application.use_cases.manage_jobs import GiveUp, Telling, Timing
from assistant.domain.entities.job import Job, Poll, Schedule
from assistant.domain.entities.timeline import shown
from assistant.domain.policies import access
from assistant.domain.policies.jobs import (
    MAX_CRONS,
    MAX_DURATION,
    MAX_IN_ANSWER,
    MAX_PEOPLE,
    MAX_TEXT,
    next_run,
    upcoming,
)
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser

SHOWN = 3  # of the next checks
# require_trusted also refuses requests that another website makes from this computer's browser.
router = APIRouter(prefix="/jobs", dependencies=[Depends(require_trusted)])


class ChosenTiming(BaseModel):
    every: Annotated[int, Field(ge=0, le=60 * 24 * 14)] = 0  # minutes
    cron: Annotated[
        list[Annotated[str, Field(max_length=100)]], Field(max_length=MAX_CRONS)
    ] = []
    until: AwareDatetime | None = None


class Told(BaseModel):
    people: Annotated[list[UUID], Field(max_length=access.MAX_PEOPLE)]
    message: Annotated[str, Field(max_length=MAX_TEXT)]
    sure: bool = False


class ChosenEnd(BaseModel):
    """When to stop waiting for people or a record: a length, or a time."""

    hours: Annotated[int, Field(ge=0, le=24 * MAX_DURATION.days)] = 0
    until: AwareDatetime | None = None


class Confirmed(BaseModel):
    give_up: ChosenEnd | None = None
    chat_ids: Annotated[list[str], Field(max_length=MAX_PEOPLE)] | None = None
    direct: bool = False
    timing: ChosenTiming | None = None
    telling: Told | None = None


class Seen(BaseModel):
    ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]


def as_dict(job: Job) -> dict:
    data = {**asdict(job), "kind": type(job.details).__name__.lower(), "steps": shown(job.steps)}
    del data["trace"]  # only for the Monitoring & Metrics page
    del data["told"]  # it is in the chat already
    return data


def _upcoming(job: Job, now: datetime) -> list[datetime]:
    """What the timing of a regular check comes to, before it is started."""
    if job.status != "waiting" or not isinstance(job.details, Poll):
        return []
    return upcoming(job.details, now, SHOWN)


def _with_next_run(job: Job, now: datetime) -> Job:
    """Temporal starts the weekly ones by itself, so their next time is not stored."""
    if job.status != "running" or not isinstance(job.details, Schedule):
        return job
    return replace(job, next_at=next_run(job.details, now))


@router.get("")
async def list_jobs(
    request: Request,
    user: CurrentUser,
    ids: Annotated[list[UUID] | None, Query(max_length=MAX_IN_ANSWER)] = None,
) -> dict:
    """The latest ones, or those asked for."""
    if not user.jobs.configured:
        return {"configured": False, "items": [], "problem": ""}
    found = await (user.jobs.get([str(i) for i in ids]) if ids else user.jobs.recent())
    container = request.app.state.container
    now = datetime.now(ZoneInfo(container.settings.timezone))
    link = container.scheduler.link
    return {
        "configured": True,
        "items": [
            {
                **as_dict(_with_next_run(job, now)),
                "temporal": link(job),
                "upcoming": _upcoming(job, now),
            }
            for job in found
        ],
        "problem": container.scheduler.problem,
    }


@router.post("/{job_id}/confirm")
async def confirm(job_id: UUID, body: Confirmed, user: CurrentUser) -> dict:
    manage = user.manage_jobs
    timing = Timing(**dict(body.timing)) if body.timing else None
    told = body.telling
    telling = Telling([str(p) for p in told.people], told.message, told.sure) if told else None
    give_up = GiveUp(**dict(body.give_up)) if body.give_up else None
    return as_dict(
        await manage.confirm(str(job_id), body.chat_ids, body.direct, timing, telling, give_up)
    )


@router.post("/{job_id}/end")
async def change_end(job_id: UUID, body: ChosenEnd, user: CurrentUser) -> dict:
    """Gives something that is running more or less time."""
    return as_dict(await user.manage_jobs.change(str(job_id), GiveUp(**dict(body))))


@router.post("/{job_id}/again")
async def again(job_id: UUID, user: CurrentUser) -> dict:
    """Prepares the same for those who did not answer. It then waits for one more click."""
    return as_dict(await user.manage_jobs.again(str(job_id)))


@router.post("/{job_id}/dismiss")
async def dismiss(job_id: UUID, user: CurrentUser) -> dict:
    return as_dict(await user.manage_jobs.dismiss(str(job_id)))


@router.post("/{job_id}/cancel")
async def cancel(job_id: UUID, user: CurrentUser) -> dict:
    return as_dict(await user.manage_jobs.cancel(str(job_id)))


@router.post("/seen", status_code=204)
async def seen(body: Seen, user: CurrentUser) -> None:
    await user.jobs.seen([str(i) for i in body.ids])
