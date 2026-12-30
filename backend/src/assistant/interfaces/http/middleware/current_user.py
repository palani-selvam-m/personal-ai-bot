from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response

from assistant.config import Settings
from assistant.container import Workspace
from assistant.domain.entities.identity import Identity, Login
from assistant.infrastructure.security.sessions import CONFIRM_WITHIN, MAX_AGE_SECONDS

SESSION_COOKIE = "tl_session"
LOGIN_COOKIE = "tl_login"  # signed in with Google or Microsoft, not yet confirmed by the ERP
STATE_COOKIE = "tl_login_state"


@dataclass(frozen=True)
class Visitor:
    """Who a request comes from, by its cookies alone. At most one of these is set."""

    user: Identity | None = None
    login: Login | None = None


async def visitor(request: Request) -> Visitor:
    container = request.app.state.container
    if login := container.sessions.login(request.cookies.get(LOGIN_COOKIE, "")):
        return Visitor(login=login)
    user_id = container.sessions.user(request.cookies.get(SESSION_COOKIE, ""))
    return Visitor(user=await container.person(user_id) if user_id else None)


def start_session(response: Response, request: Request, user_id: str) -> None:
    _set(
        response,
        request,
        SESSION_COOKIE,
        request.app.state.container.sessions.create(user_id),
        MAX_AGE_SECONDS,
    )
    response.delete_cookie(LOGIN_COOKIE)


def start_confirming(response: Response, request: Request, login: Login) -> None:
    """Whoever was signed in before is signed out: this may be somebody else."""
    cookie = request.app.state.container.sessions.create_login(login)
    _set(response, request, LOGIN_COOKIE, cookie, CONFIRM_WITHIN)
    response.delete_cookie(SESSION_COOKIE)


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
    user = (await visitor(request)).user
    if not user:
        raise HTTPException(401, "Sign in first.")
    if not user.ready:
        raise HTTPException(401, "Confirm with the ERP who you are first.")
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
