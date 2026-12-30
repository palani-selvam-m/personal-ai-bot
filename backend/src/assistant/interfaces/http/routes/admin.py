"""The team chart: everyone's role and who they report to. Only on the computer running the app."""

from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from assistant.domain.policies.team_chart import ROLES
from assistant.infrastructure.persistence.org_chart import PostgresOrgChart
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import CurrentUser, may_edit_chart


def require_editor(request: Request, user: CurrentUser) -> None:
    if not may_edit_chart(request.app.state.container.settings, user.identity):
        raise HTTPException(403, "Only the people in ADMIN_EMAILS can open the team chart.")


router = APIRouter(
    prefix="/admin", dependencies=[Depends(require_trusted), Depends(require_editor)]
)


def _configured(request: Request) -> bool:
    container = request.app.state.container
    return container.settings.onboarding_enabled and container.org.configured


def _org(request: Request) -> PostgresOrgChart:
    if not _configured(request):
        raise HTTPException(404, "The team chart needs sign-in and a database.")
    return request.app.state.container.org


Org = Annotated[PostgresOrgChart, Depends(_org)]


class NewPlace(BaseModel):
    role: str
    reports_to: UUID | None = None


@router.get("/chart")
async def get_chart(request: Request) -> dict:
    roles = [{"id": role, "name": name} for role, name in ROLES.items()]  # highest first
    if not _configured(request):
        return {"configured": False, "roles": roles, "people": []}
    people = await request.app.state.container.org.people()
    return {"configured": True, "roles": roles, "people": [asdict(p) for p in people]}


@router.put("/chart/{user_id}", status_code=204)
async def place(user_id: UUID, body: NewPlace, org: Org, user: CurrentUser) -> None:
    await org.place(user.identity.id, str(user_id), body.role, str(body.reports_to or ""))


@router.delete("/chart/{user_id}", status_code=204)
async def remove(user_id: UUID, org: Org, user: CurrentUser) -> None:
    await org.remove(user.identity.id, str(user_id))


@router.get("/photos/{employee_id}")
async def photo(employee_id: str, user: CurrentUser) -> Response:
    found = await user.mcp.team_photo(employee_id) if "erp" in user.mcp.configured else None
    if not found:
        raise HTTPException(404)
    content, kind = found
    headers = {"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"}
    return Response(content, media_type=kind, headers=headers)
