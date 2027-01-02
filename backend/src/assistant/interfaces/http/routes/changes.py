from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from assistant.domain.entities.change import Change
from assistant.domain.policies.access import MAX_TEXT
from assistant.domain.policies.control import MAX_HELD
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser

router = APIRouter(prefix="/changes", dependencies=[Depends(require_trusted)])
Ids = Annotated[list[UUID], Field(min_length=1, max_length=MAX_HELD)]
Text = Annotated[str, Field(max_length=MAX_TEXT)]


class Chosen(BaseModel):
    ids: Ids


class Confirmed(Chosen):
    texts: dict[UUID, Text] = Field(default={}, max_length=MAX_HELD)  # those the owner edited


def as_dict(change: Change) -> dict:
    """What the card shows. The raw call stays on the server."""
    data = asdict(change)
    del data["args"], data["before"]
    return data


@router.get("")
async def list_changes(
    user: CurrentUser, ids: Annotated[list[UUID] | None, Query(max_length=MAX_HELD)] = None
) -> dict:
    """The latest ones, or those asked for."""
    store = user.changes
    if not store.configured:
        return {"configured": False, "items": []}
    found = await (store.get([str(i) for i in ids]) if ids else store.recent())
    return {"configured": True, "items": [as_dict(c) for c in found]}


@router.post("/confirm")
async def confirm(body: Confirmed, user: CurrentUser) -> list[dict]:
    texts = {str(i): text for i, text in body.texts.items()}
    done = await user.decide_changes.confirm([str(i) for i in body.ids], texts)
    return [as_dict(c) for c in done]


@router.post("/dismiss")
async def dismiss(body: Chosen, user: CurrentUser) -> list[dict]:
    return [as_dict(c) for c in await user.decide_changes.dismiss([str(i) for i in body.ids])]


@router.post("/settle")
async def settle(body: Chosen, user: CurrentUser) -> list[dict]:
    """It was unclear whether it was done, and the user saw that it was."""
    return [as_dict(c) for c in await user.decide_changes.settle([str(i) for i in body.ids])]


@router.post("/reopen")
async def reopen(body: Chosen, user: CurrentUser) -> list[dict]:
    """It failed or was unclear, and the user wants it again. It then waits for one more click."""
    return [as_dict(c) for c in await user.decide_changes.reopen([str(i) for i in body.ids])]
