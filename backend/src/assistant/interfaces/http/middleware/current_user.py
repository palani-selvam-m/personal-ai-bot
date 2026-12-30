from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response

from assistant.config import Settings
from assistant.container import Workspace
from assistant.domain.entities.identity import Identity
from assistant.infrastructure.security.sessions import MAX_AGE_SECONDS

SESSION_COOKIE = "tl_session"
STATE_COOKIE = "tl_login_state"


async def signed_in_user(request: Request) -> Identity | None:
    """Who a request comes from, by its cookie alone. Nobody, once the ERP has to say it again."""
    container = request.app.state.container
    user_id = container.sessions.user(request.cookies.get(SESSION_COOKIE, ""))
    user = await container.person(user_id) if user_id else None
    return user if user and user.ready else None


def start_session(response: Response, request: Request, user_id: str) -> None:
    _set(
        response,
        request,
        SESSION_COOKIE,
        request.app.state.container.sessions.create(user_id),
        MAX_AGE_SECONDS,
    )


def tie_to_browser(response: Response, request: Request, state: str) -> None:
    """So that a sign-in can only be finished in the browser that started it."""
    _set(response, request, STATE_COOKIE, state, 900)


def _set(response: Response, request: Request, name: str, value: str, max_age: int) -> None:
    hosted = bool(request.app.state.container.settings.public_url)
    response.set_cookie(name, value, max_age=max_age, httponly=True, samesite="lax", secure=hosted)


async def current_workspace(request: Request) -> Workspace:
    """Who the user is comes only from the sign-in cookie."""
    container = request.app.state.container
    if not container.settings.onboarding_enabled:
        return await container.single_user()
    user = await signed_in_user(request)
    if not user:
        raise HTTPException(401, "Sign in first.")
    return container.workspace(user.id)


def may_edit_chart(settings: Settings, user: Identity) -> bool:
    """By what the ERP confirmed, not by the address someone signed in with. "*" is everyone."""
    listed = {email.strip().lower() for email in settings.admin_emails.split(",")} - {""}
    return not listed or "*" in listed or user.email in listed


def may_see_activity(settings: Settings, user: Identity) -> bool:
    """It shows what everyone does, so ADMIN_EMAILS must say who: "*" is everyone, empty is nobody.
    With sign-in off there is one user, who runs the app."""
    if not settings.onboarding_enabled:
        return True
    listed = {email.strip().lower() for email in settings.admin_emails.split(",")} - {""}
    return "*" in listed or user.email.lower() in listed


CurrentUser = Annotated[Workspace, Depends(current_workspace)]
