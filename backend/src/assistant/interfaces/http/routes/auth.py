from fastapi import APIRouter, Depends, HTTPException, Request, Response

from assistant.domain.policies.team_chart import ROLES
from assistant.interfaces.http.middleware.access import require_trusted
from assistant.interfaces.http.middleware.current_user import (
    SESSION_COOKIE,
    CurrentUser,
    may_edit_chart,
    may_see_activity,
    signed_in_user,
    start_session,
)

router = APIRouter(prefix="/auth")
trusted = [Depends(require_trusted)]


@router.get("/me")
async def me(request: Request, response: Response) -> dict:
    """`step`: what comes next, "sign_in" (at /connections/erp/start) or "ready"."""
    container = request.app.state.container
    nobody = {
        "enabled": container.settings.onboarding_enabled,
        "step": "sign_in",
        "email": None,
        "name": "",
        "employee_id": "",
        "setup_done": False,
        "may_edit_chart": False,
        "may_see_activity": False,
        "role": "",
        "company": container.settings.company_name,
        "tools_open": container.settings.tools_open,
        "desktop_app": False,
    }
    if not container.settings.onboarding_enabled:
        return {**nobody, "step": "ready", "may_see_activity": container.traces.configured}
    user = await signed_in_user(request)
    if not user:
        return nobody
    start_session(response, request, user.id)
    return {
        **nobody,
        "step": "ready",
        "email": user.email,
        "name": user.name,
        "employee_id": user.employee_id,
        "setup_done": user.setup_done,
        "may_edit_chart": may_edit_chart(container.settings, user),
        "may_see_activity": container.traces.configured
        and may_see_activity(container.settings, user),
        "desktop_app": container.settings.installer.is_file(),
        "role": ROLES.get(await container.role_of(user.id), ""),
    }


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
