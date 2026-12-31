import time
from collections.abc import AsyncIterator
from dataclasses import asdict

from fastapi import APIRouter, Depends, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent

from assistant.application.ports.live import RunPart
from assistant.domain.entities.run import Run
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser, signed_in_user
from assistant.interfaces.http.routes import ask

CHECK_EVERY = 60  # seconds between looking whether the user may still be here
ALIVE_EVERY = 20  # seconds of silence at most: a page cannot see that its connection is dead

# With sign-in off, a visitor through a tunnel is not the user, and must not see what is theirs.
router = APIRouter(prefix="/events", dependencies=[Depends(require_trusted)])


def run_dict(run: Run) -> dict:
    return {**asdict(run), "answer": ask.as_dict(run.answer) if run.answer else None}


def _part(part: RunPart | Run) -> dict:
    if isinstance(part, Run):
        return {"type": "run", "run": run_dict(part)}
    return {"id": part.run_id, **ask.event_dict(part.event)}


@router.get("", response_class=EventSourceResponse)
async def events(request: Request, user: CurrentUser) -> AsyncIterator[ServerSentEvent]:
    """Stays open, and tells the page what is new. It begins with how things stand, so nothing is
    missed while the page was away: it then reads everything else once more."""
    container = request.app.state.container
    me = user.identity.id
    cut_off = await container.run_answers.cut_off(me, user.runs)
    with container.live.connect(me) as page:
        # Nothing may wait between these two, or a part would be in both or in neither.
        runs = [*cut_off, *container.run_answers.now(me)]
        yield ServerSentEvent(event="ready", data={"runs": [run_dict(run) for run in runs]})
        checked = time.monotonic()
        while (news := await page.next(ALIVE_EVERY)) is not None:
            topics, parts = news
            for part in parts:
                yield ServerSentEvent(event="run", data=_part(part))
            for topic in topics:
                yield ServerSentEvent(event="changed", data={"topic": topic})
            if not (topics or parts):
                yield ServerSentEvent(event="alive", data={})
            if time.monotonic() - checked >= CHECK_EVERY:
                if container.settings.onboarding_enabled and not await signed_in_user(request):
                    return  # the page comes back, is refused, and asks for the sign-in
                checked = time.monotonic()
