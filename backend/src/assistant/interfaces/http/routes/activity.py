"""What the app did, for how long and at what cost. Only for the people in ADMIN_EMAILS."""

import asyncio
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from assistant.container import Container
from assistant.infrastructure.persistence.traces import PAGE
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser, may_see_activity


def require_administrator(request: Request, user: CurrentUser) -> None:
    container = request.app.state.container
    if not may_see_activity(container.settings, user.identity):
        raise HTTPException(403, "Only the people in ADMIN_EMAILS can see the activity.")
    if not container.traces.configured:
        raise HTTPException(404, "The activity needs a database.")


router = APIRouter(
    prefix="/activity",
    dependencies=[Depends(require_trusted), Depends(require_administrator)],
)


class BotsSwitch(BaseModel):
    paused: bool


Days = Annotated[int, Query(ge=1, le=365)]
Number = Annotated[str, Query(pattern="^([0-9a-f]{32})?$")]


def _coded(container: Container, rows: list[dict]) -> list[dict]:
    """With the code that stands for the person in Langfuse."""
    return [{**row, "code": container.langfuse.person(row["user_id"])} for row in rows]


@router.get("/overview")
async def overview(request: Request, days: Annotated[int, Query(ge=1, le=90)] = 7) -> dict:
    container = request.app.state.container
    found = await container.traces.overview(days)
    return {
        **found,
        "people": _coded(container, found["people"]),
        "lost": container.trace_writer.lost,
        "free": container.settings.ai_provider == "gemini",
        "langfuse": container.langfuse.configured,
    }


@router.put("/bots", status_code=204)
async def switch_bots(body: BotsSwitch, request: Request) -> None:
    """Stops bots from answering each other, or lets them go on. People's own bots go on anyway."""
    breaker = request.app.state.container.breaker
    await asyncio.to_thread(breaker.stop if body.paused else breaker.go_on)


@router.get("/requests")
async def requests(
    request: Request,
    days: Days = 7,
    person: UUID | None = None,
    kind: Annotated[str, Query(max_length=20)] = "",
    status: Literal["", "running", "done", "failed", "stopped", "interrupted"] = "",
    before: Number = "",
) -> dict:
    return await _page(
        request,
        days,
        person=str(person or ""),
        kind=kind,
        status=status,
        before=before,
    )


@router.get("/events")
async def events(request: Request, days: Days = 7, before: Number = "") -> dict:
    """Sign-ins and connections."""
    return await _page(request, days, events=True, before=before)


@router.get("/requests/{trace_id}")
async def one(request: Request, trace_id: str) -> dict:
    container = request.app.state.container
    found = await container.traces.one(trace_id)
    if found is None:
        raise HTTPException(404, "That entry no longer exists.")
    link = await container.langfuse.link(trace_id) if found["ai_calls"] else ""
    return {**found, "langfuse": link}


async def _page(request: Request, days: int, **wanted) -> dict:
    rows = await request.app.state.container.traces.list(days, **wanted)
    return {"items": rows[:PAGE], "more": len(rows) > PAGE}
