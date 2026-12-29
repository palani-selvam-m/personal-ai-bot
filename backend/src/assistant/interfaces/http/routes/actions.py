from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from assistant.domain.policies.actions import MAX_AT_ONCE
from assistant.interfaces.http.middleware.local_only import require_local

# require_local also refuses requests that another website makes from this computer's browser.
router = APIRouter(prefix="/actions", dependencies=[Depends(require_local)])
Ids = Annotated[list[UUID], Field(min_length=1, max_length=MAX_AT_ONCE)]


class Chosen(BaseModel):
    ids: Ids


@router.get("")
async def list_actions(
    request: Request, ids: Annotated[list[UUID] | None, Query(max_length=MAX_AT_ONCE)] = None
) -> dict:
    """The latest ones, or those asked for."""
    store = request.app.state.container.actions
    if not store.configured:
        return {"configured": False, "items": []}
    found = await (store.get([str(i) for i in ids]) if ids else store.recent())
    return {"configured": True, "items": [asdict(a) for a in found]}


@router.post("/confirm")
async def confirm(body: Chosen, request: Request) -> list[dict]:
    decide = request.app.state.container.decide_actions
    return [asdict(a) for a in await decide.confirm([str(i) for i in body.ids])]


@router.post("/dismiss")
async def dismiss(body: Chosen, request: Request) -> list[dict]:
    decide = request.app.state.container.decide_actions
    return [asdict(a) for a in await decide.dismiss([str(i) for i in body.ids])]
