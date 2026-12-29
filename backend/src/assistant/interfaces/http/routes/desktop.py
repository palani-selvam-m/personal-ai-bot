from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from assistant.interfaces.http.middleware.current_user import CurrentUser, start_session
from assistant.interfaces.http.middleware.local_only import require_local

router = APIRouter(prefix="/auth/desktop", dependencies=[Depends(require_local)])


class Allow(BaseModel):
    challenge: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class Claim(BaseModel):
    code: str = Field(max_length=100)
    secret: str = Field(min_length=32, max_length=100)


@router.post("/allow")
def allow(body: Allow, request: Request, user: CurrentUser) -> dict[str, str]:
    """The user, signed in to the browser, lets the floating assistant use their account."""
    if not user.identity.employee_id:  # onboarding is off
        raise HTTPException(404)
    links = request.app.state.container.desktop_links
    return {"code": links.allow(user.identity.id, body.challenge)}


@router.post("/claim", status_code=204)
async def claim(body: Claim, request: Request, response: Response) -> None:
    container = request.app.state.container
    user_id = container.desktop_links.claim(body.code, body.secret)
    user = await container.person(user_id) if user_id else None
    if not user or not user.ready:
        raise HTTPException(403, "This permission is no longer valid. Please try again.")
    start_session(response, request, user.id)


@router.get("/installer")
def installer(request: Request, _: CurrentUser) -> FileResponse:
    file = request.app.state.container.settings.installer
    if not file.is_file():
        raise HTTPException(404, "The floating robot is not available yet.")
    return FileResponse(file, filename=file.name, media_type="application/octet-stream")
