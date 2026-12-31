"""Answers that are made whether or not a page is open. What they say comes through /events."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from assistant.domain.entities.run import Run
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser
from assistant.interfaces.http.routes.ask import AskRequest, spoken

router = APIRouter(prefix="/runs", dependencies=[Depends(require_trusted)])


class NewRun(AskRequest):
    id: UUID


@router.post("", status_code=202)
async def start(body: NewRun, request: Request, user: CurrentUser) -> None:
    arguments = body.arguments(request)
    run = Run(
        str(body.id), str(body.conversation_id or ""), body.question.strip(), datetime.now(UTC)
    )
    await request.app.state.container.run_answers.start(
        user.identity.id,
        run,
        lambda: user.ask_agent.stream(**arguments),
        user.runs,
        lambda error: spoken(error, request),
    )


@router.post("/{run_id}/stop", status_code=204)
async def stop(run_id: UUID, request: Request, user: CurrentUser) -> None:
    request.app.state.container.run_answers.stop(user.identity.id, str(run_id))


@router.delete("/{run_id}", status_code=204)
async def dismiss(run_id: UUID, request: Request, user: CurrentUser) -> None:
    await request.app.state.container.run_answers.dismiss(
        user.identity.id, str(run_id), user.runs
    )
