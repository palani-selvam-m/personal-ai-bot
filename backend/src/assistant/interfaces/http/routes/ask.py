import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import asdict
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request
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
from assistant.interfaces.http.middleware.access import is_trusted, require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser
from assistant.interfaces.http.routes import changes, jobs

router = APIRouter()
PING_EVERY = 15  # seconds; a proxy such as Cloudflare ends a connection that stays silent


class HistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    history: list[HistoryItem] = []
    mentions: list[UUID] = Field(default=[], max_length=50)  # picked with @
    conversation_id: UUID | None = None  # chosen by the client; without it the chat is not saved

    def arguments(self, request: Request) -> dict:
        # Like changing connections: a visitor through a plain tunnel may not be the user, so they
        # cannot teach the assistant, prepare changes or follow-ups, or add to the saved chats.
        trusted = is_trusted(request)
        saved = trusted and self.conversation_id
        return {
            "question": self.question,
            "history": [Message(item.role, item.content) for item in self.history],
            "conversation_id": str(self.conversation_id) if saved else None,
            "can_teach": trusted,
            "can_act": trusted,
            "can_follow_up": trusted,
            "can_ask_people": trusted,
            "mentions": [str(m) for m in dict.fromkeys(self.mentions)] if trusted else [],
        }


class Feedback(BaseModel):
    rating: Literal["up", "down"]
    trace: str = Field(default="", pattern="^([0-9a-f]{32})?$")  # which answer it is about
    tools_used: list[str] = Field(default=[], max_length=50)


def as_dict(answer: Answer) -> dict:
    data = {
        **asdict(answer),
        "jobs": [jobs.as_dict(job) for job in answer.jobs],
        "changes": [changes.as_dict(change) for change in answer.changes],
    }
    for inside in ("failed", "evidence", "unproven", "asks"):  # the warnings say it to the user
        del data[inside]
    if not data["trace"]:
        del data["trace"]  # there is no record that a rating could belong to
    if not data["sources"]:
        del data["sources"]  # nothing was fetched, so there is nothing to list
    return data


PING = '{"type": "ping"}\n'


def spoken(error: Exception, request: Request) -> str:
    """The details help whoever runs the app; for everyone else they are in its log."""
    if request.app.state.container.settings.public_url:
        return "Something went wrong. Try again, or tell the person running the app."
    return f"{type(error).__name__}: {error}"


def event_dict(event: AnswerEvent) -> dict:
    match event:
        case Progress(text):
            return {"type": "progress", "text": text}
        case TextDelta(text):
            return {"type": "delta", "text": text}
        case TextReset():
            return {"type": "reset"}
        case Answer():
            return {"type": "done", **as_dict(event)}


def as_line(event: AnswerEvent) -> str:
    return json.dumps(jsonable_encoder(event_dict(event))) + "\n"


async def with_pings(events: AsyncIterator[AnswerEvent]) -> AsyncIterator[AnswerEvent | None]:
    """The same events, and None whenever nothing has happened for a while."""
    waiting = asyncio.ensure_future(anext(events))
    try:
        while True:
            done, _ = await asyncio.wait([waiting], timeout=PING_EVERY)
            if not done:
                yield None
                continue
            try:
                event = waiting.result()
            except StopAsyncIteration:
                return
            yield event
            waiting = asyncio.ensure_future(anext(events))
    finally:
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)


@router.post("/ask")
async def ask(body: AskRequest, request: Request, user: CurrentUser) -> dict:
    return as_dict(await user.ask_agent(**body.arguments(request)))


@router.post("/ask/stream")
async def ask_stream(body: AskRequest, request: Request, user: CurrentUser) -> StreamingResponse:
    """The answer as it is made, one JSON object per line. Disconnecting stops the work.

    Only for visitors who may not listen to /events; everyone else uses /runs."""
    ask_agent = user.ask_agent

    async def lines() -> AsyncIterator[str]:
        # The status is already sent by now, so a failure has to be a line of its own.
        try:
            async with aclosing(ask_agent.stream(**body.arguments(request))) as events:
                async with aclosing(with_pings(events)) as parts:
                    async for event in parts:
                        yield as_line(event) if event else PING
        except DomainError as error:
            yield json.dumps({"type": "error", "detail": str(error)}) + "\n"
        except Exception as error:
            logging.getLogger("assistant").exception("Request failed")
            detail = spoken(error, request)
            yield json.dumps({"type": "error", "detail": detail}) + "\n"

    return StreamingResponse(
        lines(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache, no-transform"},
    )


class ExampleNote(BaseModel):
    note: str = Field(default="", max_length=1000)


Trace = Annotated[str, Path(pattern="^[0-9a-f]{32}$")]


@router.post("/feedback", status_code=204)
async def feedback(body: Feedback, request: Request, user: CurrentUser) -> None:
    if body.trace and user.ratings.configured and is_trusted(request):
        await user.ratings.rate(body.trace, body.rating, body.tools_used)
        return
    log = request.app.state.container.feedback
    await asyncio.to_thread(log.add, body.rating, body.tools_used)


@router.put("/feedback/{trace}/example", status_code=204, dependencies=[Depends(require_trusted)])
async def allow_example(trace: Trace, body: ExampleNote, user: CurrentUser) -> None:
    """The user agrees that the developer reads this question and answer, to make a test of it."""
    await user.ratings.allow(trace, body.note)


@router.delete(
    "/feedback/{trace}/example", status_code=204, dependencies=[Depends(require_trusted)]
)
async def take_back_example(trace: Trace, user: CurrentUser) -> None:
    await user.ratings.take_back(trace)
