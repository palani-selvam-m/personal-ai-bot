from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from assistant.domain.entities.answer import Message

router = APIRouter()


class HistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    history: list[HistoryItem] = []


@router.post("/ask")
async def ask(body: AskRequest, request: Request) -> dict:
    history = [Message(item.role, item.content) for item in body.history]
    answer = await request.app.state.container.ask_agent(body.question, history)
    return {"text": answer.text, "tools_used": answer.tools_used, "warnings": answer.warnings}
