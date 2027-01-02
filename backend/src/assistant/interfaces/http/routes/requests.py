import asyncio
from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from assistant.application.ports.requests import Member
from assistant.application.use_cases.orchestrator import left
from assistant.domain.entities.timeline import ref, shown
from assistant.domain.policies.access import MAX_TEXT, SHARING_DEFAULTS, RequestType, Sharing
from assistant.domain.policies.team_chart import ROLES, Chart
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser


def require_onboarding(request: Request) -> None:
    if not request.app.state.container.settings.onboarding_enabled:
        raise HTTPException(404)


router = APIRouter(
    prefix="/requests", dependencies=[Depends(require_onboarding), Depends(require_trusted)]
)
_refreshing: set[asyncio.Task] = set()


class Choice(BaseModel):
    request: RequestType
    choice: Sharing


class Decision(BaseModel):
    send: bool
    text: str = Field(default="", max_length=2 * MAX_TEXT)


class Message(BaseModel):
    text: str = Field(max_length=MAX_TEXT)
    draft: str = Field(default="", max_length=2 * MAX_TEXT)  # as the owner has it before them


def _refresh_profile(request: Request, user: CurrentUser, now: bool = False) -> None:
    """In the background: it reads the ERP, and nobody waits for it."""
    work = request.app.state.container.profiles.refresh(user.identity, user.mcp, now)
    task = asyncio.create_task(work)
    _refreshing.add(task)
    task.add_done_callback(_refreshing.discard)


def _name(people: dict[str, Member], user_id: str) -> str:
    person = people.get(user_id)
    return (person and (person.name or person.email)) or "Someone"


def _role(chart: Chart, user_id: str) -> str:
    place = chart.places.get(user_id)
    return ROLES[place.role] if place else ""


def _lines(log: list[dict]) -> list[dict]:
    """One line for each question, with everything it was about. The log has the newest first."""
    lines: dict[str, dict] = {}
    for row in log:
        line = lines.setdefault(
            row["exchange"] or f"row {row['id']}",
            {
                "id": row["exchange"],  # empty for older ones, whose texts were not kept
                "at": row["at"],
                "requester": row["requester"],
                "origin": row["origin"],
                "outcome": row["outcome"],
                "requests": [],
            },
        )
        if row["request"] not in line["requests"]:
            line["requests"].append(row["request"])
    return list(lines.values())


@router.get("")
async def overview(request: Request, user: CurrentUser) -> dict:
    """What waits for me, what I share, and who asked about me."""
    container = request.app.state.container
    store = container.request_store
    if not store.configured:
        return {"configured": False, "pending": [], "sharing": {}, "log": []}
    _refresh_profile(request, user)
    chosen = await store.sharing(user.identity.id)
    waiting = await store.waiting(user.identity.id)
    log = await store.log_about(user.identity.id)
    people = await store.people(
        {p for r in waiting for p in (r.requester, r.origin) if p}
        | {p for r in log for p in (r["requester"], r["origin"]) if p}
    )
    chart = await container.org.chart()
    return {
        "configured": True,
        "pending": [
            {
                "id": r.id,
                "from": _name(people, r.origin or r.requester),
                "from_role": _role(chart, r.origin or r.requester),
                "through": _name(people, r.requester) if r.origin else "",
                "topics": r.topics,
                "question": r.question,
                "status": r.status,
                "draft": r.draft,
                "note": r.note,
                "wanted": r.wanted,
                "talk": [{"by": line.by, "text": line.text} for line in r.talk],
                "left": left(r),
                "notice": r.notice,
                "created_at": r.created_at,
                "expires_at": r.expires_at,
            }
            for r in waiting
        ],
        "sharing": {kind: chosen.get(kind, start) for kind, start in SHARING_DEFAULTS.items()},
        "log": [
            {
                **row,
                "requester": _name(people, row["origin"] or row["requester"]),
                "role": _role(chart, row["origin"] or row["requester"]),
                "through": _name(people, row["requester"]) if row["origin"] else "",
                "origin": "",
            }
            for row in _lines(log)
        ],
    }


@router.get("/bots")
async def bots(request: Request, user: CurrentUser) -> dict:
    """Whether assistants answer each other at the moment."""
    return asdict(await asyncio.to_thread(request.app.state.container.breaker.state))


@router.get("/people")
async def people(request: Request, user: CurrentUser) -> list[dict]:
    """Whom I can mention with @: those below me on the team chart."""
    container = request.app.state.container
    if not (container.request_store.configured and container.org.configured):
        return []
    found = (await container.org.chart()).all_below(user.identity.id)
    known = await container.request_store.profiles([p.user_id for p in found])
    return [
        {"id": p.user_id, "name": p.name, "title": p.described_as, "ready": p.user_id in known}
        for p in sorted(found, key=lambda p: p.name.lower())
    ]


@router.get("/photos/{person}")
async def photo(person: str, request: Request, user: CurrentUser) -> Response:
    """Someone on a timeline, as far as the user's own ERP account may see their picture."""
    container = request.app.state.container
    if not (container.org.configured and "erp" in user.mcp.configured):
        raise HTTPException(404)
    employees = await container.org.employees()
    employee = next((number for number, who in employees.items() if ref(who) == person), "")
    found = await user.mcp.team_photo(employee) if employee else None
    if not found:
        raise HTTPException(404)
    content, kind = found
    headers = {"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"}
    return Response(content, media_type=kind, headers=headers)


@router.get("/log/{exchange_id}")
async def exchange(exchange_id: UUID, request: Request, user: CurrentUser) -> dict:
    """What was asked about me, and exactly what was said."""
    store = request.app.state.container.request_store
    found = await store.exchange(user.identity.id, str(exchange_id))
    if found is None:
        raise HTTPException(404, "This conversation is no longer kept.")
    return {
        "question": found.question,
        "answer": found.answer,
        "note": found.note,
        "steps": shown(found.steps),
    }


@router.put("/sharing", status_code=204)
async def save_sharing(body: Choice, request: Request, user: CurrentUser) -> None:
    if body.request not in SHARING_DEFAULTS:
        raise HTTPException(400, "That is not something you can share.")
    await request.app.state.container.request_store.save_sharing(
        user.identity.id, body.request, body.choice
    )
    if body.choice is Sharing.ALLOW:
        _refresh_profile(request, user, now=True)
    else:  # what others are matched with must go at once
        await request.app.state.container.profiles.refresh(user.identity, user.mcp, now=True)


@router.post("/{request_id}/draft", status_code=204)
async def redraft(request_id: UUID, request: Request, user: CurrentUser) -> None:
    """Has my assistant prepare the draft again. Nothing is sent."""
    await request.app.state.container.orchestrator.redraft(user.identity.id, str(request_id))


@router.post("/{request_id}/talk", status_code=204)
async def talk(request_id: UUID, body: Message, request: Request, user: CurrentUser) -> None:
    """Tells my assistant what I know about it, or where to look. Nothing is sent."""
    await request.app.state.container.orchestrator.talk(
        user.identity.id, str(request_id), body.text, body.draft
    )


@router.post("/{request_id}", status_code=204)
async def decide(request_id: UUID, body: Decision, request: Request, user: CurrentUser) -> None:
    await request.app.state.container.orchestrator.decide(
        user.identity.id, str(request_id), body.send, body.text
    )
