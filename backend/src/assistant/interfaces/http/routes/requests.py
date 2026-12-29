from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from assistant.domain.policies.access import SHARING_DEFAULTS, RequestType, Sharing
from assistant.interfaces.http.middleware.current_user import CurrentUser
from assistant.interfaces.http.middleware.local_only import require_local


def require_onboarding(request: Request) -> None:
    if not request.app.state.container.settings.onboarding_enabled:
        raise HTTPException(404)


router = APIRouter(
    prefix="/requests", dependencies=[Depends(require_onboarding), Depends(require_local)]
)


class NewRequest(BaseModel):
    owner: str = Field(min_length=3, max_length=200)
    request: RequestType


class Choice(BaseModel):
    request: RequestType
    choice: Sharing


class Answer(BaseModel):
    approve: bool


@router.get("")
def overview(request: Request, user: CurrentUser) -> dict:
    """What waits for me, what I share, and who asked about me."""
    store = request.app.state.container.request_store
    chosen = store.sharing(user.email)
    return {
        "pending": store.pending_for(user.email),
        "sharing": {kind: chosen.get(kind, start) for kind, start in SHARING_DEFAULTS.items()},
        "log": store.log_about(user.email),
    }


@router.put("/sharing", status_code=204)
def save_sharing(body: Choice, request: Request, user: CurrentUser) -> None:
    if body.request not in SHARING_DEFAULTS:
        raise HTTPException(400, "That is not something you can share.")
    request.app.state.container.request_store.save_sharing(user.email, body.request, body.choice)


@router.post("")
async def send(body: NewRequest, request: Request, user: CurrentUser) -> dict:
    reply = await request.app.state.container.bot_requests.send(
        user.email, body.owner, body.request
    )
    return {"outcome": reply.outcome, "request_id": reply.request_id, "answer": reply.answer}


@router.post("/{request_id}", status_code=204)
def resolve(request_id: int, body: Answer, request: Request, user: CurrentUser) -> None:
    request.app.state.container.bot_requests.resolve(user.email, request_id, body.approve)


@router.get("/{request_id}")
async def collect(request_id: int, request: Request, user: CurrentUser) -> dict:
    reply = await request.app.state.container.bot_requests.collect(user.email, request_id)
    return {"outcome": reply.outcome, "request_id": reply.request_id, "answer": reply.answer}
