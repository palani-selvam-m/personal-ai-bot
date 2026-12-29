from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from assistant.domain.errors import DomainError
from assistant.interfaces.http.middleware.current_user import (
    SESSION_COOKIE,
    STATE_COOKIE,
    CurrentUser,
    signed_in_email,
    start_session,
)
from assistant.interfaces.http.middleware.local_only import require_local

router = APIRouter(prefix="/auth")
local = [Depends(require_local)]


@router.get("/me")
def me(request: Request, response: Response) -> dict:
    enabled = request.app.state.container.settings.onboarding_enabled
    email = signed_in_email(request) if enabled else None
    if email:
        start_session(response, request, email)
    done = bool(email) and request.app.state.container.database.setup_done(email)
    return {"enabled": enabled, "email": email, "setup_done": done}


@router.get("/google/start", dependencies=local)
def google_start(request: Request, email: str = "") -> RedirectResponse:
    container = request.app.state.container
    if not container.settings.onboarding_enabled:
        raise HTTPException(404)
    url, state = container.login.start(email.strip())
    response = RedirectResponse(url)
    # Ties the answer from Google to this browser.
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax")
    return response


@router.get("/microsoft/start", dependencies=local)
def microsoft_start(request: Request, email: str = "") -> RedirectResponse:
    container = request.app.state.container
    if not container.settings.onboarding_enabled:
        raise HTTPException(404)
    try:
        url, state = container.microsoft_login.start(email.strip())
    except DomainError as error:
        home = container.settings.frontend_origin
        return RedirectResponse(f"{home}/?{urlencode({'error': str(error)})}")
    response = RedirectResponse(url)
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax")
    return response


@router.put("/setup", status_code=204, dependencies=local)
def finish_setup(request: Request, user: CurrentUser) -> None:
    if not user.email:  # onboarding is off
        raise HTTPException(404)
    request.app.state.container.database.finish_setup(user.email)


@router.post("/logout", status_code=204, dependencies=local)
def logout(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE)
