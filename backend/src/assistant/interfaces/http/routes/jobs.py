from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from assistant.domain.entities.job import Job
from assistant.domain.policies.jobs import MAX_IN_ANSWER, MAX_PEOPLE
from assistant.interfaces.http.middleware.local_only import require_local

# require_local also refuses requests that another website makes from this computer's browser.
router = APIRouter(prefix="/jobs", dependencies=[Depends(require_local)])


class Confirmed(BaseModel):
    chat_ids: Annotated[list[str], Field(max_length=MAX_PEOPLE)] | None = None


class Seen(BaseModel):
    ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]


def as_dict(job: Job) -> dict:
    return {**asdict(job), "kind": type(job.details).__name__.lower()}


@router.get("")
async def list_jobs(
    request: Request, ids: Annotated[list[UUID] | None, Query(max_length=MAX_IN_ANSWER)] = None
) -> dict:
    """The latest ones, or those asked for."""
    container = request.app.state.container
    if not container.jobs.configured:
        return {"configured": False, "items": [], "problem": ""}
    found = await (container.jobs.get([str(i) for i in ids]) if ids else container.jobs.recent())
    return {
        "configured": True,
        "items": [as_dict(job) for job in found],
        "problem": container.scheduler.problem,
    }


@router.post("/{job_id}/confirm")
async def confirm(job_id: UUID, body: Confirmed, request: Request) -> dict:
    manage = request.app.state.container.manage_jobs
    return as_dict(await manage.confirm(str(job_id), body.chat_ids))


@router.post("/{job_id}/dismiss")
async def dismiss(job_id: UUID, request: Request) -> dict:
    return as_dict(await request.app.state.container.manage_jobs.dismiss(str(job_id)))


@router.post("/{job_id}/cancel")
async def cancel(job_id: UUID, request: Request) -> dict:
    return as_dict(await request.app.state.container.manage_jobs.cancel(str(job_id)))


@router.post("/seen", status_code=204)
async def seen(body: Seen, request: Request) -> None:
    await request.app.state.container.jobs.seen([str(i) for i in body.ids])
