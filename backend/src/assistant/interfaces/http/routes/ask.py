from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from assistant.domain.entities.answer import Message
from assistant.interfaces.http.middleware.current_user import CurrentUser

router = APIRouter()


class HistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    history: list[HistoryItem] = []


@router.post("/ask")
async def ask(body: AskRequest, user: CurrentUser) -> dict:
    history = [Message(item.role, item.content) for item in body.history]
    answer = await user.ask_agent(body.question, history)
    return {"text": answer.text, "tools_used": answer.tools_used, "warnings": answer.warnings}
