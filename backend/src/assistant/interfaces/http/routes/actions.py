from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from assistant.domain.policies.actions import MAX_AT_ONCE
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser

# require_trusted also refuses requests that another website makes from this computer's browser.
router = APIRouter(prefix="/actions", dependencies=[Depends(require_trusted)])
Ids = Annotated[list[UUID], Field(min_length=1, max_length=MAX_AT_ONCE)]


class Chosen(BaseModel):
    ids: Ids


@router.get("")
async def list_actions(
    user: CurrentUser, ids: Annotated[list[UUID] | None, Query(max_length=MAX_AT_ONCE)] = None
) -> dict:
    """The latest ones, or those asked for."""
    store = user.actions
    if not store.configured:
        return {"configured": False, "items": []}
    found = await (store.get([str(i) for i in ids]) if ids else store.recent())
    return {"configured": True, "items": [asdict(a) for a in found]}


@router.post("/confirm")
async def confirm(body: Chosen, user: CurrentUser) -> list[dict]:
    decide = user.decide_actions
    return [asdict(a) for a in await decide.confirm([str(i) for i in body.ids])]


@router.post("/dismiss")
async def dismiss(body: Chosen, user: CurrentUser) -> list[dict]:
    decide = user.decide_actions
    return [asdict(a) for a in await decide.dismiss([str(i) for i in body.ids])]


@router.post("/settle")
async def settle(body: Chosen, user: CurrentUser) -> list[dict]:
    """It was unclear whether it was done, and the user saw that it was."""
    return [asdict(a) for a in await user.decide_actions.settle([str(i) for i in body.ids])]


@router.post("/reopen")
async def reopen(body: Chosen, user: CurrentUser) -> list[dict]:
    """It failed or was unclear, and the user wants it again. It then waits for one more click."""
    return [asdict(a) for a in await user.decide_actions.reopen([str(i) for i in body.ids])]
