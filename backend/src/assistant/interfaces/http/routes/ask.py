import json
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import asdict
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from assistant.domain.entities.answer import (
    Answer,
    AnswerEvent,
    Message,
    Progress,
    TextDelta,
    TextReset,
)
from assistant.domain.errors import DomainError
from assistant.interfaces.http.middleware.current_user import CurrentUser
from assistant.interfaces.http.middleware.local_only import is_local
from assistant.interfaces.http.routes import jobs

router = APIRouter()


class HistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    history: list[HistoryItem] = []
    conversation_id: UUID | None = None  # chosen by the client; without it the chat is not saved

    def arguments(self, request: Request) -> dict:
        # Like changing connections: a visitor through a tunnel may not be the user, so they
        # cannot teach the assistant, prepare changes or follow-ups, or add to the saved chats.
        local = is_local(request)
        saved = local and self.conversation_id
        return {
            "question": self.question,
            "history": [Message(item.role, item.content) for item in self.history],
            "conversation_id": str(self.conversation_id) if saved else None,
            "can_teach": local,
            "can_act": local,
            "can_follow_up": local,
            "can_ask_people": local,
        }


class Feedback(BaseModel):
    rating: Literal["up", "down"]
    tools_used: list[str] = Field(default=[], max_length=50)


def as_dict(answer: Answer) -> dict:
    data = {**asdict(answer), "jobs": [jobs.as_dict(job) for job in answer.jobs]}
    if not data["sources"]:
        del data["sources"]  # nothing was fetched, so there is nothing to list
    return data


def as_line(event: AnswerEvent) -> str:
    match event:
        case Progress(text):
            data = {"type": "progress", "text": text}
        case TextDelta(text):
            data = {"type": "delta", "text": text}
        case TextReset():
            data = {"type": "reset"}
        case Answer():
            data = {"type": "done", **as_dict(event)}
    return json.dumps(jsonable_encoder(data)) + "\n"


@router.post("/ask")
async def ask(body: AskRequest, request: Request, user: CurrentUser) -> dict:
    return as_dict(await user.ask_agent(**body.arguments(request)))


@router.post("/ask/stream")
async def ask_stream(body: AskRequest, request: Request, user: CurrentUser) -> StreamingResponse:
    """The answer as it is made, one JSON object per line. Disconnecting stops the work."""
    ask_agent = user.ask_agent

    async def lines() -> AsyncIterator[str]:
        # The status is already sent by now, so a failure has to be a line of its own.
        try:
            async with aclosing(ask_agent.stream(**body.arguments(request))) as events:
                async for event in events:
                    yield as_line(event)
        except DomainError as error:
            yield json.dumps({"type": "error", "detail": str(error)}) + "\n"
        except Exception as error:
            logging.getLogger("assistant").exception("Request failed")
            detail = f"{type(error).__name__}: {error}"
            yield json.dumps({"type": "error", "detail": detail}) + "\n"

    return StreamingResponse(
        lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"}
    )

@router.post("/feedback", status_code=204)
def feedback(body: Feedback, request: Request, user: CurrentUser) -> None:
    request.app.state.container.feedback.add(body.rating, body.tools_used)
