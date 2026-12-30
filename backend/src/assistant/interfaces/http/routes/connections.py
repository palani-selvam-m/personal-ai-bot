import asyncio
import logging
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, Field

from assistant.container import Container, Workspace
from assistant.domain.errors import AnotherBrowser, DomainError, NotCompleted
from assistant.infrastructure.errors import explain
from assistant.infrastructure.sources.mcp import is_read_only
from assistant.interfaces.http.middleware.access import is_trusted, require_trusted
from assistant.interfaces.http.middleware.current_user import (
    STATE_COOKIE,
    CurrentUser,
    current_workspace,
    start_confirming,
    start_session,
    tie_to_browser,
    visitor,
)

router = APIRouter(prefix="/connections")
trusted = [Depends(require_trusted)]


def _record(
    request: Request, kind: str, name: str, user_id: str = "", error: Exception | None = None
) -> None:
    request.app.state.container.tracer.of(user_id).event(kind, name, error)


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
    editable = is_trusted(request)

    gmail = "connected" if user.gmail.connected else "disconnected"
    if not user.gmail.configured:
        gmail = "not_configured"
    items = [_item("gmail", gmail, user.gmail.account, _describe(user.gmail.tools()))]
    items[0]["broken"] = user.gmail.broken

    if user.outlook:
        outlook = "connected" if user.outlook.connected else "disconnected"
        if not user.outlook.configured:
            outlook = "not_configured"
        tools = _describe(user.outlook.tools())
        items.append(_item("outlook", outlook, user.outlook.account, tools))
        items[-1]["broken"] = user.outlook.broken

    items.append(await _erp_status(user, editable))

    if "teams" not in user.mcp.configured:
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

    # Signed-in users cannot change the ERP address, so they do not need it either.
    own = not user.identity.employee_id
    erp_url = user.config.erp()["url"] if editable and own else ""
    # Like the ERP address, the user's name is not shown to remote visitors.
    user_name = await user.mcp.user_name() if editable and "erp" in user.mcp.configured else ""
    return {"editable": editable, "erp_url": erp_url, "user_name": user_name, "items": items}


@router.get("/erp/photo", dependencies=trusted)
async def erp_photo(user: CurrentUser) -> Response:
    photo = await user.mcp.user_photo() if "erp" in user.mcp.configured else None
    if not photo:
        raise HTTPException(404)
    content, kind = photo
    headers = {"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"}
    return Response(content, media_type=kind, headers=headers)


@router.put("/gmail/config", status_code=204, dependencies=trusted)
def gmail_config(
    body: GoogleClient, user: CurrentUser
) -> None:
    user.config.save_google(body.client_id, body.client_secret)
    user.gmail.disconnect()


@router.get("/gmail/start", dependencies=trusted)
def gmail_start(user: CurrentUser) -> RedirectResponse:
    return RedirectResponse(user.gmail.authorization_url())


async def _start_session(
    request: Request, login, provider: str, state: str, code: str
) -> RedirectResponse:
    """Finishes the app sign-in with Google or Microsoft. A new account, or one that the ERP can
    no longer be asked about, first goes to the step where the ERP confirms who it is."""
    container = request.app.state.container
    if request.cookies.get(STATE_COOKIE) != state:
        raise AnotherBrowser("Start the sign-in again in this browser.")
    account = await asyncio.to_thread(login.finish, state, code)
    user = await asyncio.to_thread(container.vault.opened_by, account)
    if user:
        user = await container.still_employed(user, now=True)
    response = RedirectResponse(container.settings.frontend_origin)
    if user and user.ready:
        await asyncio.to_thread(container.vault.signed_in, user.id, account)
        start_session(response, request, user.id)
        _record(request, "sign_in", provider, user.id)
    else:
        start_confirming(response, request, account)
        _record(request, "sign_in", f"{provider}, not yet confirmed")
    response.delete_cookie(STATE_COOKIE)
    return response


def _failed(home: str, provider: str, failure: Exception) -> RedirectResponse:
    logging.getLogger("assistant").warning(
        "%s sign-in failed: %s", provider, type(failure).__name__
    )
    known = isinstance(failure, DomainError)
    said = str(failure)[:300] if known else f"The {provider} sign-in failed. Try again."
    return RedirectResponse(f"{home}/?{urlencode({'error': said})}")


async def _signed_in(request: Request) -> Workspace:
    try:
        return await current_workspace(request)
    except HTTPException as error:
        raise DomainError(str(error.detail)) from error


@router.get("/outlook/start", dependencies=trusted)
def outlook_start(user: CurrentUser) -> RedirectResponse:
    if user.outlook is None:
        raise DomainError("Outlook needs onboarding to be on.")
    return RedirectResponse(user.outlook.authorization_url())


@router.get("/outlook/callback", dependencies=trusted)
async def outlook_callback(
    request: Request, state: str = "", code: str = "", error: str = ""
) -> RedirectResponse:
    """Microsoft returns here for both the app sign-in and the Outlook connection."""
    container = request.app.state.container
    home = container.settings.frontend_origin
    signing_in, who = container.microsoft_login.pending(state), ""
    try:
        if error or not code:
            said = error or "no code returned"
            raise NotCompleted(f"Microsoft sign-in was not completed: {said}")
        if signing_in:
            return await _start_session(
                request, container.microsoft_login, "microsoft", state, code
            )
        user = await _signed_in(request)
        who = user.identity.id
        if user.outlook is None:
            raise DomainError("Sign in first.")
        await asyncio.to_thread(user.outlook.finish, state, code)
        _record(request, "connect", "outlook", who)
        return RedirectResponse(f"{home}/?connected=1")
    except Exception as failure:
        what = ("sign_in", "microsoft") if signing_in else ("connect", "outlook")
        _record(request, *what, who, failure)
        return _failed(home, "Microsoft", failure)


@router.delete("/outlook", status_code=204, dependencies=trusted)
def outlook_disconnect(request: Request, user: CurrentUser) -> None:
    if user.outlook:
        user.outlook.disconnect()
        _record(request, "disconnect", "outlook", user.identity.id)


@router.get("/gmail/callback", dependencies=trusted)
async def gmail_callback(
    request: Request, state: str = "", code: str = "", error: str = ""
) -> RedirectResponse:
    """Google returns here for both the app sign-in and the Gmail connection."""
    container = request.app.state.container
    home = container.settings.frontend_origin
    signing_in, who = container.login.pending(state), ""
    try:
        if error or not code:
            raise NotCompleted(f"Google sign-in was not completed: {error or 'no code returned'}")
        if signing_in:
            return await _start_session(request, container.login, "google", state, code)
        user = await _signed_in(request)
        who = user.identity.id
        await asyncio.to_thread(user.gmail.finish, state, code)
        _record(request, "connect", "gmail", who)
        return RedirectResponse(f"{home}/?connected=1")
    except Exception as failure:
        what = ("sign_in", "google") if signing_in else ("connect", "gmail")
        _record(request, *what, who, failure)
        return _failed(home, "Google", failure)


@router.delete("/gmail", status_code=204, dependencies=trusted)
def gmail_disconnect(request: Request, user: CurrentUser) -> None:
    user.gmail.disconnect()
    _record(request, "disconnect", "gmail", user.identity.id)


@router.put("/erp", status_code=204, dependencies=trusted)
def erp_save(
    body: ErpServer, user: CurrentUser
) -> None:
    user.config.save_erp(body.url, body.token)


@router.get("/erp/tools", dependencies=trusted)
async def erp_tools(user: CurrentUser) -> list[dict]:
    if "erp" not in user.mcp.configured:
        return []
    return _describe(await user.mcp.all_tools("erp"), user.mcp.allowed_names("erp"))


@router.put("/erp/tools", status_code=204, dependencies=trusted)
def erp_allow(
    body: ErpTools, user: CurrentUser
) -> None:
    user.config.save_erp_tools(body.allowed)


@router.delete("/erp", status_code=204, dependencies=trusted)
def erp_delete(request: Request, user: CurrentUser) -> None:
    user.config.delete_erp()
    user.erp_oauth.forget()
    _record(request, "disconnect", "erp", user.identity.id)


@router.get("/erp/start", dependencies=trusted)
async def erp_start(request: Request) -> RedirectResponse:
    """For confirming who someone is, and for connecting the ERP again later."""
    container = request.app.state.container
    if not container.settings.onboarding_enabled:
        user = await container.single_user()
        url = user.config.erp()["url"]
        if not url:
            raise DomainError("Save the ERP MCP URL first.")
        return RedirectResponse(await asyncio.to_thread(user.erp_oauth.start, url))
    try:
        who = await visitor(request)
        if not who.login and not who.user:
            raise DomainError("Sign in first.")
        try:
            url, state = await asyncio.to_thread(container.erp_sign_in.start)
        except httpx.HTTPError as error:
            raise DomainError("The ERP cannot be reached at the moment. Try later.") from error
    except DomainError as error:
        return _back(container, error=str(error))
    response = RedirectResponse(url)
    tie_to_browser(response, request, state)
    return response


@router.get("/erp/callback", dependencies=trusted)
async def erp_callback(
    request: Request, state: str = "", code: str = "", error: str = ""
) -> RedirectResponse:
    container = request.app.state.container
    refused = f"ERP sign-in was not completed: {error or 'no code returned'}"
    if not container.settings.onboarding_enabled:
        user = await container.single_user()
        if error or not code:
            _record(request, "connect", "erp", user.identity.id, NotCompleted(refused))
            raise NotCompleted(refused)
        await asyncio.to_thread(user.erp_oauth.finish, state, code)
        _record(request, "connect", "erp", user.identity.id)
        return _back(container, connected="1")
    confirming, known_as = True, ""
    try:
        if error or not code:
            raise NotCompleted(refused)
        if request.cookies.get(STATE_COOKIE) != state:
            raise AnotherBrowser("Start the ERP sign-in again in this browser.")
        who = await visitor(request)
        confirming = not (who.user and who.user.ready)
        known_as = who.user.id if who.user else ""
        user = await container.confirm(state, code, who.login, who.user)
    except Exception as failure:
        logging.getLogger("assistant").warning("ERP sign-in failed: %s", type(failure).__name__)
        _record(request, "sign_in" if confirming else "connect", "erp", known_as, failure)
        known = isinstance(failure, DomainError)
        said = str(failure)[:300] if known else "The ERP could not be asked. Try again."
        response = _back(container, error=said)
        response.delete_cookie(STATE_COOKIE)
        return response
    _record(request, "sign_in" if confirming else "connect", "erp", user.id)
    # From the setup page this is a step in the same tab, otherwise it has a tab of its own.
    response = _back(container) if confirming else _back(container, connected="1")
    start_session(response, request, user.id)
    response.delete_cookie(STATE_COOKIE)
    return response


def _back(container: Container, **said: str) -> RedirectResponse:
    query = f"?{urlencode(said)}" if said else ""
    return RedirectResponse(f"{container.settings.frontend_origin}/{query}")


@router.post("/erp/signout", status_code=204, dependencies=trusted)
def erp_signout(request: Request, user: CurrentUser) -> None:
    user.erp_oauth.sign_out()
    _record(request, "disconnect", "erp", user.identity.id)


@router.post("/teams/login", dependencies=trusted)
async def teams_login(user: CurrentUser) -> dict:
    return await user.teams.start_login()


@router.get("/teams/login", dependencies=trusted)
def teams_login_state(user: CurrentUser) -> dict:
    return user.teams.login


@router.delete("/teams", status_code=204, dependencies=trusted)
async def teams_logout(request: Request, user: CurrentUser) -> None:
    await user.teams.logout()
    _record(request, "disconnect", "teams", user.identity.id)
