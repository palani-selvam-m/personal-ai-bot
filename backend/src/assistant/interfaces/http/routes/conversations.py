from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser

router = APIRouter(prefix="/conversations", dependencies=[Depends(require_trusted)])


class Title(BaseModel):
    title: str = Field(max_length=200)


@router.get("")
async def list_conversations(user: CurrentUser) -> dict:
    conversations = user.conversations
    if not conversations.configured:
        return {"configured": False, "items": []}
    return {"configured": True, "items": [asdict(c) for c in await conversations.all()]}


@router.get("/{conversation_id}")
async def open_conversation(conversation_id: UUID, user: CurrentUser) -> list[dict]:
    return [asdict(m) for m in await user.conversations.messages(str(conversation_id))]


@router.put("/{conversation_id}/title", status_code=204)
async def rename_conversation(conversation_id: UUID, body: Title, user: CurrentUser) -> None:
    await user.conversations.rename(str(conversation_id), body.title)


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: UUID, request: Request, user: CurrentUser
) -> None:
    await user.conversations.delete(str(conversation_id))
    questions = request.app.state.container.questions
    await questions.chat_deleted(user.identity.id, str(conversation_id))
