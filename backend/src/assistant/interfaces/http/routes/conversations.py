from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from assistant.application.ports.conversations import ConversationPort
from assistant.interfaces.http.middleware.local_only import require_local

router = APIRouter(prefix="/conversations", dependencies=[Depends(require_local)])


def _conversations(request: Request) -> ConversationPort:
    return request.app.state.container.conversations


@router.get("")
async def list_conversations(request: Request) -> dict:
    conversations = _conversations(request)
    if not conversations.configured:
        return {"configured": False, "items": []}
    return {"configured": True, "items": [asdict(c) for c in await conversations.all()]}


@router.get("/{conversation_id}")
async def open_conversation(conversation_id: UUID, request: Request) -> list[dict]:
    return [asdict(m) for m in await _conversations(request).messages(str(conversation_id))]


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: UUID, request: Request) -> None:
    await _conversations(request).delete(str(conversation_id))
