"""Messages that wait in a chat until the answer before them is there. They get in through /runs."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from assistant.application.use_cases.queue_questions import Asker, QueueQuestions
from assistant.domain.entities.run import Queued
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser
from assistant.interfaces.http.routes.ask import spoken

router = APIRouter(prefix="/queue/{chat}", dependencies=[Depends(require_trusted)])


def _asker(request: Request, user: CurrentUser) -> Asker:
    def answer(queued: Queued, stopped: str):
        # It was written by the user on a trusted page, or it would not be in their queue. What was
        # said before is read from the saved chat.
        return user.ask_agent.stream(
            queued.question,
            [],
            queued.conversation_id,
            can_teach=True,
            can_act=True,
            can_follow_up=True,
            can_ask_people=True,
            mentions=queued.mentions,
            stopped=stopped,
        )

    return Asker(
        user.identity.id, user.runs, user.queue, answer, lambda error: spoken(error, request)
    )


def _questions(request: Request) -> QueueQuestions:
    return request.app.state.container.questions


TheAsker = Annotated[Asker, Depends(_asker)]
Questions = Annotated[QueueQuestions, Depends(_questions)]


class Reworded(BaseModel):
    question: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    mentions: list[UUID] = Field(default=[], max_length=50)


@router.get("")
async def waiting(chat: UUID, asker: TheAsker, questions: Questions) -> dict:
    found, why = await questions.waiting(asker, str(chat))
    items = [{"id": q.id, "question": q.question, "mentions": q.mentions} for q in found]
    return {"configured": asker.queue.configured, "items": items, "paused": why}


@router.post("/continue", status_code=204)
async def go_on(chat: UUID, asker: TheAsker, questions: Questions) -> None:
    await questions.go_on(asker, str(chat))


@router.post("/{queued_id}/now", status_code=204)
async def now(chat: UUID, queued_id: UUID, asker: TheAsker, questions: Questions) -> None:
    await questions.now(asker, str(chat), str(queued_id))


@router.post("/{queued_id}/edit", status_code=204)
async def edit(chat: UUID, queued_id: UUID, asker: TheAsker, questions: Questions) -> None:
    await questions.edit(asker, str(chat), str(queued_id))


@router.delete("/{queued_id}/edit", status_code=204)
async def leave(chat: UUID, queued_id: UUID, asker: TheAsker, questions: Questions) -> None:
    await questions.edited(asker, str(chat), str(queued_id), None)


@router.put("/{queued_id}", status_code=204)
async def reword(
    chat: UUID, queued_id: UUID, body: Reworded, asker: TheAsker, questions: Questions
) -> None:
    mentions = tuple(str(m) for m in dict.fromkeys(body.mentions))
    new = Queued(str(queued_id), str(chat), body.question.strip(), mentions)
    await questions.edited(asker, str(chat), str(queued_id), new)


@router.delete("/{queued_id}", status_code=204)
async def remove(chat: UUID, queued_id: UUID, asker: TheAsker, questions: Questions) -> None:
    await questions.remove(asker, str(chat), str(queued_id))
