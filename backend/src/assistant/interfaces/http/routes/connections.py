from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from assistant.domain.errors import DomainError
from assistant.infrastructure.sources.mcp import is_read_only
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


def _reason(error: BaseException) -> str:
    """The MCP client wraps failures in exception groups. Show the real one."""
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return str(error)[:300]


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


async def _erp_status(container, editable: bool) -> dict:
    if "erp" not in container.mcp.configured:
        return _item("erp", "not_configured")
    erp = container.config.erp()
    signed_in = bool(erp["url"]) and container.erp_oauth.signed_in(erp["url"])
    try:
        allowed = container.mcp.allowed_names("erp")
        tools = _describe(await container.mcp.all_tools("erp"), allowed)
    except Exception as error:
        # Without any token the server simply refuses: that is "sign in", not a fault.
        if erp["url"] and not signed_in and not erp["token"]:
            return _item("erp", "disconnected", "Sign in needed")
        item = _item("erp", "error", _reason(error) if editable else "")
    else:
        count = sum(t["allowed"] for t in tools)
        detail = f"{count} read tools allowed" if count else "Choose which tools to allow"
        item = _item("erp", "connected" if count else "disconnected", detail, tools)
    return {**item, "signed_in": signed_in}


@router.get("")
async def status(request: Request) -> dict:
    container = request.app.state.container
    editable = is_local(request)

    gmail = "connected" if container.gmail.connected else "disconnected"
    if not container.gmail.configured:
        gmail = "not_configured"
    items = [_item("gmail", gmail, tools=_describe(container.gmail.tools()))]

    items.append(await _erp_status(container, editable))

    if "teams" not in container.mcp.configured:
        items.append(_item("teams", "not_configured"))
    else:
        try:
            allowed = container.mcp.allowed_names("teams")
            tools = _describe(await container.mcp.all_tools("teams"), allowed)
            signed_in = (await container.teams.status()).get("signedIn")
            state = "connected" if signed_in else "disconnected"
            items.append(_item("teams", state, tools=tools))
        except Exception as error:
            items.append(_item("teams", "error", str(error) if editable else ""))

    erp_url = container.config.erp()["url"] if editable else ""
    return {"editable": editable, "erp_url": erp_url, "items": items}


@router.put("/gmail/config", status_code=204, dependencies=local)
def gmail_config(body: GoogleClient, request: Request) -> None:
    request.app.state.container.config.save_google(body.client_id, body.client_secret)


@router.get("/gmail/start", dependencies=local)
def gmail_start(request: Request) -> RedirectResponse:
    return RedirectResponse(request.app.state.container.gmail.authorization_url())


@router.get("/gmail/callback", dependencies=local)
def gmail_callback(request: Request, state: str, code: str) -> RedirectResponse:
    container = request.app.state.container
    container.gmail.finish(state, code)
    return RedirectResponse(container.settings.frontend_origin)


@router.delete("/gmail", status_code=204, dependencies=local)
def gmail_disconnect(request: Request) -> None:
    request.app.state.container.gmail.disconnect()


@router.put("/erp", status_code=204, dependencies=local)
def erp_save(body: ErpServer, request: Request) -> None:
    request.app.state.container.config.save_erp(body.url, body.token)


@router.get("/erp/tools", dependencies=local)
async def erp_tools(request: Request) -> list[dict]:
    container = request.app.state.container
    allowed = container.mcp.allowed_names("erp")
    if "erp" not in container.mcp.configured:
        return []
    return [
        {
            "name": tool.name,
            "description": (tool.description or "").strip().split("\n")[0][:200],
            "allowed": tool.name in allowed and is_read_only(tool),
            "read_only": is_read_only(tool),
        }
        for tool in await container.mcp.all_tools("erp")
    ]


@router.put("/erp/tools", status_code=204, dependencies=local)
def erp_allow(body: ErpTools, request: Request) -> None:
    request.app.state.container.config.save_erp_tools(body.allowed)


@router.delete("/erp", status_code=204, dependencies=local)
def erp_delete(request: Request) -> None:
    container = request.app.state.container
    container.erp_oauth.forget()
    container.config.delete_erp()


@router.get("/erp/start", dependencies=local)
def erp_start(request: Request) -> RedirectResponse:
    container = request.app.state.container
    url = container.config.erp()["url"]
    if not url:
        raise DomainError("Save the ERP MCP URL first.")
    return RedirectResponse(container.erp_oauth.start(url))


@router.get("/erp/callback", dependencies=local)
def erp_callback(
    request: Request, state: str = "", code: str = "", error: str = ""
) -> RedirectResponse:
    container = request.app.state.container
    if error or not code:
        raise DomainError(f"ERP sign-in was not completed: {error or 'no code returned'}")
    container.erp_oauth.finish(state, code)
    return RedirectResponse(container.settings.frontend_origin)


@router.post("/erp/signout", status_code=204, dependencies=local)
def erp_signout(request: Request) -> None:
    request.app.state.container.erp_oauth.sign_out()


@router.post("/teams/login", dependencies=local)
async def teams_login(request: Request) -> dict:
    return await request.app.state.container.teams.start_login()


@router.get("/teams/login", dependencies=local)
def teams_login_state(request: Request) -> dict:
    return request.app.state.container.teams.login


@router.delete("/teams", status_code=204, dependencies=local)
async def teams_logout(request: Request) -> None:
    await request.app.state.container.teams.logout()
