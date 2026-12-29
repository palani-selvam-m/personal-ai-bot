import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field

from assistant.container import Workspace
from assistant.domain.errors import DomainError
from assistant.infrastructure.errors import explain
from assistant.infrastructure.sources.mcp import is_read_only
from assistant.interfaces.http.middleware.current_user import (
    STATE_COOKIE,
    CurrentUser,
    signed_in_email,
    start_session,
)
from assistant.interfaces.http.middleware.local_only import is_local, require_local

router = APIRouter(prefix="/connections")
local = [Depends(require_local)]


class GoogleClient(BaseModel):
    client_id: str = Field(min_length=1, max_length=300)
    client_secret: str = Field(min_length=1, max_length=300)


class ErpServer(BaseModel):
    url: str = Field(min_length=1, max_length=500)
    token: str = Field(default="", max_length=4000)


class ErpTools(BaseModel):
    allowed: list[str]


def _item(name: str, status: str, detail: str = "", tools: list[dict] | None = None) -> dict:
    return {"name": name, "status": status, "detail": detail, "tools": tools or []}


def _describe(tools: list, allowed: set[str] | None = None) -> list[dict]:
    """Tools for the sidebar. `allowed` says whether the assistant may use each one."""
    listed = [
        {
            "name": tool.name,
            "description": (tool.description or "").strip().split("\n")[0][:200],
            "allowed": allowed is None or (tool.name in allowed and is_read_only(tool)),
            "read_only": allowed is None or is_read_only(tool),
        }
        for tool in tools
    ]
    return sorted(listed, key=lambda t: (not t["allowed"], t["name"]))


async def _erp_status(user: Workspace, editable: bool) -> dict:
    if "erp" not in user.mcp.configured:
        return _item("erp", "not_configured")
    erp = user.config.erp()
    signed_in = bool(erp["url"]) and user.erp_oauth.signed_in(erp["url"])
    try:
        allowed = user.mcp.allowed_names("erp")
        tools = _describe(await user.mcp.all_tools("erp"), allowed)
    except Exception as error:
        # The attempt may have found the sign-in ended and removed it.
        signed_in = bool(erp["url"]) and user.erp_oauth.signed_in(erp["url"])
        # Without any token the server simply refuses: that is "sign in", not a fault.
        if erp["url"] and not signed_in and not erp["token"]:
            return _item("erp", "disconnected", "Sign in needed")
        item = _item("erp", "error", explain(error) if editable else "")
    else:
        count = sum(t["allowed"] for t in tools)
        detail = f"{count} read tools allowed" if count else "Choose which tools to allow"
        item = _item("erp", "connected" if count else "disconnected", detail, tools)
    return {**item, "signed_in": signed_in}


@router.get("")
async def status(request: Request, user: CurrentUser) -> dict:
    container = request.app.state.container
    editable = is_local(request)

    gmail = "connected" if user.gmail.connected else "disconnected"
    if not user.gmail.configured:
        gmail = "not_configured"
    items = [_item("gmail", gmail, user.gmail.account, _describe(user.gmail.tools()))]

    if user.outlook:
        outlook = "connected" if user.outlook.connected else "disconnected"
        if not user.outlook.configured:
            outlook = "not_configured"
        tools = _describe(user.outlook.tools())
        items.append(_item("outlook", outlook, user.outlook.account, tools))

    items.append(await _erp_status(user, editable))

    onboarding = container.settings.onboarding_enabled
    owner = container.teams_owner() if onboarding else ""
    if owner and owner != user.email:
        items.append(_item("teams", "unavailable", "Connected by another user of this computer"))
    elif onboarding and not owner and container.settings.teams_script():
        items.append(_item("teams", "disconnected"))
    elif "teams" not in user.mcp.configured:
        items.append(_item("teams", "not_configured"))
    else:
        try:
            allowed = user.mcp.allowed_names("teams")
            tools = _describe(await user.mcp.all_tools("teams"), allowed)
            signed_in = (await user.teams.status()).get("signedIn")
            state = "connected" if signed_in else "disconnected"
            items.append(_item("teams", state, tools=tools))
        except Exception as error:
            items.append(_item("teams", "error", explain(error) if editable else ""))

    erp_url = user.config.erp()["url"] if editable else ""
    # Like the ERP address, the user's name is not shown to remote visitors.
    user_name = await user.mcp.user_name() if editable and "erp" in user.mcp.configured else ""
    return {"editable": editable, "erp_url": erp_url, "user_name": user_name, "items": items}


@router.get("/erp/photo", dependencies=local)
async def erp_photo(user: CurrentUser) -> Response:
    photo = await user.mcp.user_photo() if "erp" in user.mcp.configured else None
    if not photo:
        raise HTTPException(404)
    content, kind = photo
    headers = {"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"}
    return Response(content, media_type=kind, headers=headers)


@router.put("/gmail/config", status_code=204, dependencies=local)
def gmail_config(
    body: GoogleClient, request: Request, user: CurrentUser
) -> None:
    request.app.state.container.config.save_google(body.client_id, body.client_secret)
    user.gmail.disconnect()


@router.get("/gmail/start", dependencies=local)
def gmail_start(user: CurrentUser) -> RedirectResponse:
    return RedirectResponse(user.gmail.authorization_url())


def _start_session(request: Request, login, state: str, code: str) -> RedirectResponse:
    """Finishes the app sign-in with Google or Microsoft."""
    container = request.app.state.container
    if request.cookies.get(STATE_COOKIE) != state:
        raise DomainError("Start the sign-in again in this browser.")
    email = login.finish(state, code)
    provider = "microsoft" if login is container.microsoft_login else "google"
    container.database.record_sign_in(email, provider)
    response = RedirectResponse(container.settings.frontend_origin)
    start_session(response, request, email)
    response.delete_cookie(STATE_COOKIE)
    return response


@router.get("/outlook/start", dependencies=local)
def outlook_start(user: CurrentUser) -> RedirectResponse:
    if user.outlook is None:
        raise DomainError("Outlook needs onboarding to be on.")
    return RedirectResponse(user.outlook.authorization_url())


@router.get("/outlook/callback", dependencies=local)
def outlook_callback(
    request: Request, state: str = "", code: str = "", error: str = ""
) -> RedirectResponse:
    """Microsoft returns here for both the app sign-in and the Outlook connection."""
    container = request.app.state.container
    home = container.settings.frontend_origin
    try:
        if error or not code:
            raise DomainError(f"Microsoft sign-in was not completed: {error or 'no code returned'}")
        if container.microsoft_login.pending(state):
            return _start_session(request, container.microsoft_login, state, code)
        email = signed_in_email(request)
        if not email or not container.settings.onboarding_enabled:
            raise DomainError("Sign in first.")
        container.workspace(email).outlook.finish(state, code)
        return RedirectResponse(f"{home}/?connected=1")
    except Exception as failure:
        kind = type(failure).__name__
        logging.getLogger("assistant").warning("Microsoft sign-in failed: %s", kind)
        return RedirectResponse(f"{home}/?{urlencode({'error': str(failure)[:300]})}")


@router.delete("/outlook", status_code=204, dependencies=local)
def outlook_disconnect(user: CurrentUser) -> None:
    if user.outlook:
        user.outlook.disconnect()


@router.get("/gmail/callback", dependencies=local)
def gmail_callback(
    request: Request, state: str = "", code: str = "", error: str = ""
) -> RedirectResponse:
    """Google returns here for both the app sign-in and the Gmail connection."""
    container = request.app.state.container
    home = container.settings.frontend_origin
    try:
        if error or not code:
            raise DomainError(f"Google sign-in was not completed: {error or 'no code returned'}")
        if container.login.pending(state):
            return _start_session(request, container.login, state, code)
        if container.settings.onboarding_enabled:
            email = signed_in_email(request)
            if not email:
                raise DomainError("Sign in first.")
            user = container.workspace(email)
        else:
            user = container.shared_workspace()
        user.gmail.finish(state, code)
        return RedirectResponse(f"{home}/?connected=1")
    except Exception as failure:
        logging.getLogger("assistant").warning("Google sign-in failed: %s", type(failure).__name__)
        return RedirectResponse(f"{home}/?{urlencode({'error': str(failure)[:300]})}")


@router.delete("/gmail", status_code=204, dependencies=local)
def gmail_disconnect(user: CurrentUser) -> None:
    user.gmail.disconnect()


@router.put("/erp", status_code=204, dependencies=local)
def erp_save(
    body: ErpServer, request: Request, user: CurrentUser
) -> None:
    request.app.state.container.config.save_erp(body.url, body.token)


@router.get("/erp/tools", dependencies=local)
async def erp_tools(user: CurrentUser) -> list[dict]:
    if "erp" not in user.mcp.configured:
        return []
    return _describe(await user.mcp.all_tools("erp"), user.mcp.allowed_names("erp"))


@router.put("/erp/tools", status_code=204, dependencies=local)
def erp_allow(
    body: ErpTools, request: Request, user: CurrentUser
) -> None:
    request.app.state.container.config.save_erp_tools(body.allowed)


@router.delete("/erp", status_code=204, dependencies=local)
def erp_delete(request: Request, user: CurrentUser) -> None:
    user.erp_oauth.forget()
    request.app.state.container.config.delete_erp()


@router.get("/erp/start", dependencies=local)
def erp_start(user: CurrentUser) -> RedirectResponse:
    url = user.config.erp()["url"]
    if not url:
        raise DomainError("Save the ERP MCP URL first.")
    return RedirectResponse(user.erp_oauth.start(url))


@router.get("/erp/callback", dependencies=local)
def erp_callback(
    request: Request,
    user: CurrentUser,
    state: str = "",
    code: str = "",
    error: str = "",
) -> RedirectResponse:
    if error or not code:
        raise DomainError(f"ERP sign-in was not completed: {error or 'no code returned'}")
    user.erp_oauth.finish(state, code)
    home = request.app.state.container.settings.frontend_origin
    return RedirectResponse(f"{home}/?connected=1")


@router.post("/erp/signout", status_code=204, dependencies=local)
def erp_signout(user: CurrentUser) -> None:
    user.erp_oauth.sign_out()


@router.post("/teams/login", dependencies=local)
async def teams_login(request: Request, user: CurrentUser) -> dict:
    container = request.app.state.container
    if container.settings.onboarding_enabled:
        await container.claim_teams(user)
    return await user.teams.start_login()


@router.get("/teams/login", dependencies=local)
def teams_login_state(user: CurrentUser) -> dict:
    return user.teams.login


@router.delete("/teams", status_code=204, dependencies=local)
async def teams_logout(request: Request, user: CurrentUser) -> None:
    container = request.app.state.container
    onboarding = container.settings.onboarding_enabled
    if onboarding and container.teams_owner() != user.email:
        raise DomainError("Teams is not connected by you.")
    await user.teams.logout()
    if onboarding:
        container.release_teams()
