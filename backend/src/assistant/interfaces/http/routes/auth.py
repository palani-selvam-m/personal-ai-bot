import asyncio
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from assistant.domain.errors import DomainError
from assistant.domain.policies.team_chart import ROLES
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import (
    LOGIN_COOKIE,
    SESSION_COOKIE,
    CurrentUser,
    may_edit_chart,
    may_see_activity,
    start_session,
    tie_to_browser,
    visitor,
)

router = APIRouter(prefix="/auth")
trusted = [Depends(require_trusted)]


@router.get("/me")
async def me(request: Request, response: Response) -> dict:
    """`step`: what comes next, "sign_in", "confirm" or "ready"."""
    container = request.app.state.container
    nobody = {
        "enabled": container.settings.onboarding_enabled,
        "microsoft": container.microsoft.configured,
        "step": "sign_in",
        "email": None,
        "name": "",
        "employee_id": "",
        "logins": [],
        "setup_done": False,
        "may_edit_chart": False,
        "may_see_activity": False,
        "role": "",
        "company": container.settings.company_name,
        "desktop_app": False,
    }
    if not container.settings.onboarding_enabled:
        return {**nobody, "step": "ready", "may_see_activity": container.traces.configured}
    who = await visitor(request)
    if who.login:
        return {**nobody, "step": "confirm", "email": who.login.email}
    if not who.user:
        return nobody
    user = who.user
    known = {"email": user.email, "name": user.name}
    if not user.ready:
        return {**nobody, **known, "step": "confirm"}
    start_session(response, request, user.id)
    return {
        **nobody,
        **known,
        "step": "ready",
        "employee_id": user.employee_id,
        "logins": await asyncio.to_thread(container.vault.logins, user.id),
        "setup_done": user.setup_done,
        "may_edit_chart": may_edit_chart(container.settings, user),
        "may_see_activity": container.traces.configured
        and may_see_activity(container.settings, user),
        "desktop_app": container.settings.installer.is_file(),
        "role": ROLES.get(await container.role_of(user.id), ""),
    }


@router.get("/google/start", dependencies=trusted)
def google_start(request: Request, email: str = "") -> RedirectResponse:
    return _start(request, request.app.state.container.login, email)


@router.get("/microsoft/start", dependencies=trusted)
def microsoft_start(request: Request, email: str = "") -> RedirectResponse:
    return _start(request, request.app.state.container.microsoft_login, email)


def _start(request: Request, login, email: str) -> RedirectResponse:
    container = request.app.state.container
    if not container.settings.onboarding_enabled:
        raise HTTPException(404)
    try:
        url, state = login.start(email.strip())
    except DomainError as error:
        home = container.settings.frontend_origin
        return RedirectResponse(f"{home}/?{urlencode({'error': str(error)})}")
    response = RedirectResponse(url)
    tie_to_browser(response, request, state)
    return response


@router.put("/setup", status_code=204, dependencies=trusted)
def finish_setup(request: Request, user: CurrentUser) -> None:
    if not user.identity.employee_id:  # onboarding is off
        raise HTTPException(404)
    request.app.state.container.vault.finish_setup(user.identity.id)


@router.post("/logout", status_code=204, dependencies=trusted)
def logout(request: Request, response: Response) -> None:
    container = request.app.state.container
    if user_id := container.sessions.user(request.cookies.get(SESSION_COOKIE, "")):
        container.tracer.of(user_id).event("sign_out", "app")
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(LOGIN_COOKIE)
