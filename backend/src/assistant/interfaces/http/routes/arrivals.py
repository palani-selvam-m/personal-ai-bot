from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from assistant.container import Container, Workspace
from assistant.domain.entities.arrival import Arrival, Channel
from assistant.domain.policies.arrivals import not_chosen
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser

router = APIRouter(prefix="/arrivals", dependencies=[Depends(require_trusted)])


class Seen(BaseModel):
    ids: list[UUID] = Field(max_length=200)


class Choice(BaseModel):
    channel: Channel
    on: bool


def _shown(item: Arrival) -> dict:
    return {k: v for k, v in asdict(item).items() if k != "external_id"}


def _offered(container: Container, user: Workspace) -> list[Channel]:
    """Where the app can hear of new messages: it is set up, and the account is connected."""
    if not user.arrivals.configured:
        return []
    return [c for c in container.keeper.channels if c in user.feeds and user.feeds[c].connected]


@router.get("")
async def recent(request: Request, user: CurrentUser) -> dict:
    offered = _offered(request.app.state.container, user)
    if not user.arrivals.configured:
        return {"configured": False, "items": [], "unseen": 0, "channels": {}}
    watches = await user.arrivals.watches()
    return {
        "configured": True,
        "items": [_shown(item) for item in await user.arrivals.recent()],
        "unseen": await user.arrivals.unseen(),
        "channels": {
            c: {"on": watch.on, "problem": watch.problem if watch.on else ""}
            for c in offered
            for watch in [watches.get(c) or not_chosen(c)]
        },
    }


@router.post("/seen", status_code=204)
async def seen(body: Seen, user: CurrentUser) -> None:
    await user.arrivals.seen([str(i) for i in body.ids])


@router.put("/settings", status_code=204)
async def choose(body: Choice, request: Request, user: CurrentUser) -> None:
    container = request.app.state.container
    if body.channel not in _offered(container, user):
        raise HTTPException(400, "New messages cannot be announced for this account.")
    await container.notice.turn(user.identity.id, body.channel, body.on)
