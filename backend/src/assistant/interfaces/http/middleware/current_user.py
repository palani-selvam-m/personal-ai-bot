from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response

from assistant.container import Workspace
from assistant.infrastructure.security.sessions import MAX_AGE_SECONDS

SESSION_COOKIE = "tl_session"
STATE_COOKIE = "tl_login_state"


def signed_in_email(request: Request) -> str | None:
    sessions = request.app.state.container.sessions
    return sessions.email(request.cookies.get(SESSION_COOKIE, ""))


def start_session(response: Response, request: Request, email: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        request.app.state.container.sessions.create(email),
        max_age=MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
    )


def current_workspace(request: Request) -> Workspace:
    """Who the user is comes only from the sign-in cookie."""
    container = request.app.state.container
    if not container.settings.onboarding_enabled:
        return container.shared_workspace()
    email = signed_in_email(request)
    if not email:
        raise HTTPException(401, "Sign in first.")
    return container.workspace(email)


CurrentUser = Annotated[Workspace, Depends(current_workspace)]
