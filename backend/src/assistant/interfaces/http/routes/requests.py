import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from assistant.application.ports.requests import Member
from assistant.domain.policies.access import MAX_TEXT, SHARING_DEFAULTS, RequestType, Sharing
from assistant.domain.policies.team_chart import ROLES, Chart
from assistant.interfaces.http.middleware.current_user import CurrentUser
from assistant.interfaces.http.middleware.local_only import require_local


def require_onboarding(request: Request) -> None:
    if not request.app.state.container.settings.onboarding_enabled:
        raise HTTPException(404)


router = APIRouter(
    prefix="/requests", dependencies=[Depends(require_onboarding), Depends(require_local)]
)
_refreshing: set[asyncio.Task] = set()


class Choice(BaseModel):
    request: RequestType
    choice: Sharing


class Decision(BaseModel):
    send: bool
    text: str = Field(default="", max_length=2 * MAX_TEXT)


def _refresh_profile(request: Request, user: CurrentUser, now: bool = False) -> None:
    """In the background: it reads the ERP, and nobody waits for it."""
    work = request.app.state.container.profiles.refresh(user.identity, user.mcp, now)
    task = asyncio.create_task(work)
    _refreshing.add(task)
    task.add_done_callback(_refreshing.discard)


def _name(people: dict[str, Member], user_id: str) -> str:
    person = people.get(user_id)
    return (person and (person.name or person.email)) or "Someone"


def _role(chart: Chart, user_id: str) -> str:
    place = chart.places.get(user_id)
    return ROLES[place.role] if place else ""


@router.get("")
async def overview(request: Request, user: CurrentUser) -> dict:
    """What waits for me, what I share, and who asked about me."""
    container = request.app.state.container
    store = container.request_store
    if not store.configured:
        return {"configured": False, "pending": [], "sharing": {}, "log": []}
    _refresh_profile(request, user)
    chosen = await store.sharing(user.identity.id)
    waiting = await store.waiting(user.identity.id)
    log = await store.log_about(user.identity.id)
    people = await store.people({r.requester for r in waiting} | {r["requester"] for r in log})
    chart = await container.org.chart()
    return {
        "configured": True,
        "pending": [
            {
                "id": r.id,
                "from": _name(people, r.requester),
                "from_role": _role(chart, r.requester),
                "topics": r.topics,
                "question": r.question,
                "status": r.status,
                "draft": r.draft,
                "note": r.note,
                "created_at": r.created_at,
                "expires_at": r.expires_at,
            }
            for r in waiting
        ],
        "sharing": {kind: chosen.get(kind, start) for kind, start in SHARING_DEFAULTS.items()},
        "log": [
            {
                **row,
                "requester": _name(people, row["requester"]),
                "role": _role(chart, row["requester"]),
            }
            for row in log
        ],
    }


@router.put("/sharing", status_code=204)
async def save_sharing(body: Choice, request: Request, user: CurrentUser) -> None:
    if body.request not in SHARING_DEFAULTS:
        raise HTTPException(400, "That is not something you can share.")
    await request.app.state.container.request_store.save_sharing(
        user.identity.id, body.request, body.choice
    )
    if body.choice is Sharing.ALLOW:
        _refresh_profile(request, user, now=True)
    else:  # what others are matched with must go at once
        await request.app.state.container.profiles.refresh(user.identity, user.mcp, now=True)


@router.post("/{request_id}", status_code=204)
async def decide(request_id: UUID, body: Decision, request: Request, user: CurrentUser) -> None:
    await request.app.state.container.orchestrator.decide(
        user.identity.id, str(request_id), body.send, body.text
    )
