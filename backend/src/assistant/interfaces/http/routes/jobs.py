from dataclasses import asdict, replace
from datetime import datetime
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from assistant.domain.entities.job import Job, Schedule
from assistant.domain.entities.timeline import shown
from assistant.domain.policies.jobs import MAX_IN_ANSWER, MAX_PEOPLE, next_run
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser

# require_trusted also refuses requests that another website makes from this computer's browser.
router = APIRouter(prefix="/jobs", dependencies=[Depends(require_trusted)])


class Confirmed(BaseModel):
    chat_ids: Annotated[list[str], Field(max_length=MAX_PEOPLE)] | None = None
    direct: bool = False


class Seen(BaseModel):
    ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]


def as_dict(job: Job) -> dict:
    data = {**asdict(job), "kind": type(job.details).__name__.lower(), "steps": shown(job.steps)}
    del data["trace"]  # only for the Monitoring & Metrics page
    return data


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
        "items": [{**as_dict(_with_next_run(job, now)), "temporal": link(job)} for job in found],
        "problem": container.scheduler.problem,
    }


@router.post("/{job_id}/confirm")
async def confirm(job_id: UUID, body: Confirmed, user: CurrentUser) -> dict:
    manage = user.manage_jobs
    return as_dict(await manage.confirm(str(job_id), body.chat_ids, body.direct))


@router.post("/{job_id}/dismiss")
async def dismiss(job_id: UUID, user: CurrentUser) -> dict:
    return as_dict(await user.manage_jobs.dismiss(str(job_id)))


@router.post("/{job_id}/cancel")
async def cancel(job_id: UUID, user: CurrentUser) -> dict:
    return as_dict(await user.manage_jobs.cancel(str(job_id)))


@router.post("/seen", status_code=204)
async def seen(body: Seen, user: CurrentUser) -> None:
    await user.jobs.seen([str(i) for i in body.ids])
