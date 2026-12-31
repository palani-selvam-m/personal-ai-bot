import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from urllib.parse import unquote, urlsplit

import httpx
from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.interceptors import MCPToolCallRequest, MCPToolCallResult
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp import ClientSession

from assistant.application import tracing
from assistant.config import Settings
from assistant.infrastructure.observability.langchain import CALLS
from assistant.infrastructure.security.connection_config import ConnectionConfig
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.erp_oauth import ErpOAuth
from assistant.infrastructure.sources.teams_folder import TeamsFolder, environment, user_folder


def server_configs(settings: Settings, config: ConnectionConfig) -> dict[str, dict]:
    servers: dict[str, dict] = {}
    erp = config.erp()
    if erp["url"]:
        servers["erp"] = {"transport": "streamable_http", "url": erp["url"]}
        if erp["token"]:
            servers["erp"]["headers"] = {"Authorization": f"Bearer {erp['token']}"}
    elif settings.erp_mcp_command:
        servers["erp"] = {
            "transport": "stdio",
            "command": settings.erp_mcp_command,
            "args": settings.erp_mcp_args,
        }
    teams = settings.teams_script()
    if teams:
        servers["teams"] = {"transport": "stdio", "command": "node", "args": [teams]}
    return servers


PHOTO_LIMIT = 3_000_000  # bytes
PEOPLE_LIMIT = 1000  # records read for the team chart's pictures


def photo_address(erp_url: str, path: str) -> str:
    """Where a picture is, or "" unless it is a file on the ERP itself.

    The ERP token goes with the request, so it must never leave the ERP's own host.
    """
    erp = urlsplit(erp_url)
    address = urlsplit(path)
    if address.netloc and (address.scheme, address.netloc) != (erp.scheme, erp.netloc):
        return ""
    if not address.path.startswith(("/files/", "/private/files/")):
        return ""
    if ".." in unquote(address.path):
        return ""
    return f"{erp.scheme}://{erp.netloc}{address.path}"


def is_read_only(tool: BaseTool) -> bool:
    """What the server says about its tool. One that says nothing counts as changing data."""
    return bool((tool.metadata or {}).get("readOnlyHint"))


def takes_object(schema: dict) -> bool:
    """Whether an argument is an object or a list, and never a plain text."""
    options = [schema, *schema.get("anyOf", [])]
    types = [option.get("type") or [] for option in options]
    kinds = {kind for t in types for kind in ([t] if isinstance(t, str) else t)}
    return bool(kinds & {"object", "array"}) and "string" not in kinds


class Objects:
    """Gemini is told that a free-form object is a text. This turns it back into the object."""

    def __init__(self) -> None:
        self._known: dict[str, set[str]] = {}

    def learn(self, tools: list[BaseTool]) -> None:
        for tool in tools:
            schema = tool.args_schema if isinstance(tool.args_schema, dict) else {}
            fields = schema.get("properties", {}).items()
            self._known[tool.name] = {name for name, field in fields if takes_object(field)}

    async def __call__(self, request: MCPToolCallRequest, call: Callable) -> MCPToolCallResult:
        args = dict(request.args)
        for name in self._known.get(request.name, ()):
            if isinstance(args.get(name), str):
                try:
                    args[name] = json.loads(args[name] or "{}")
                except ValueError:
                    pass  # the server then says what is wrong
        return await call(request.override(args=args))


class ToolSource:
    """Tools of an MCP server. Subclasses say how to reach it."""

    def __init__(self) -> None:
        self._connections: set[asyncio.Task] = set()

    def session(self, server: str) -> AbstractAsyncContextManager[ClientSession]:
        raise NotImplementedError

    @asynccontextmanager
    async def _open(
        self, server: str, wanted: Callable[[BaseTool], bool]
    ) -> AsyncIterator[list[BaseTool]]:
        """The tools share one connection while the context is open.

        Connecting for every call would cost seconds each time, and for Teams a new process.

        The connection lives in a task of its own. If the user stops the answer, cancelling must
        not reach the code that closes it, or the Teams process would be left running.
        """
        ready: asyncio.Future[list[BaseTool]] = asyncio.get_running_loop().create_future()
        finished = asyncio.Event()
        connection = asyncio.create_task(self._hold_open(server, wanted, ready, finished))
        self._connections.add(connection)  # the event loop alone would not keep it alive
        connection.add_done_callback(self._connections.discard)
        try:
            with tracing.step("connection", server):
                tools = await ready
            yield tools
        finally:
            finished.set()

    async def _hold_open(
        self,
        server: str,
        wanted: Callable[[BaseTool], bool],
        ready: asyncio.Future[list[BaseTool]],
        finished: asyncio.Event,
    ) -> None:
        try:
            async with self.session(server) as session:
                objects = Objects()
                found = await load_mcp_tools(session, tool_interceptors=[objects])
                objects.learn(found)
                tools = [t for t in found if wanted(t)]
                for item in tools:
                    item.handle_tool_error = True
                    item.callbacks = [CALLS]  # also for those that are used without the agent
                if not ready.done():
                    ready.set_result(tools)
                await finished.wait()
        except Exception as error:
            if ready.done():
                logging.getLogger("assistant").warning("Closing %s: %s", server, error)
            else:
                ready.set_exception(error)


class McpSources(ToolSource):
    def __init__(self, settings: Settings, config: ConnectionConfig, oauth: ErpOAuth) -> None:
        super().__init__()
        self._settings = settings
        self._config = config
        self._oauth = oauth
        self._user = ("", "")  # (ERP connection it was read with, full name)
        self._photo: tuple[str, tuple[bytes, str] | None] = ("", None)  # the same, for the picture
        # Colleagues' pictures: the connection, where each one is, and those already fetched.
        self._team: tuple[str, dict[str, str], dict] = ("", {}, {})
        self._team_lock = asyncio.Lock()

    @property
    def configured(self) -> list[str]:
        return list(server_configs(self._settings, self._config))

    @property
    def tools_open(self) -> bool:
        return self._settings.tools_open

    def allowed_erp_tools(self) -> set[str]:
        """What the user ticked under Connections. It does not count while TOOLS_OPEN is on."""
        return set(self._config.erp()["allowed"])

    def client(self, server: str) -> MultiServerMCPClient:
        configs = server_configs(self._settings, self._config)
        if server == "erp" and "url" in configs["erp"]:
            token = self._oauth.access_token(configs["erp"]["url"])
            if token:
                configs["erp"]["headers"] = {"Authorization": f"Bearer {token}"}
        return MultiServerMCPClient({server: configs[server]})

    @property
    def erp_url(self) -> str:
        return self._config.erp()["url"]

    async def user_name(self) -> str:
        """The signed-in user's full name from the ERP, or "" if it cannot be told."""
        try:
            connection = str(self.client("erp").connections)
            if self._user[0] != connection:
                async with self.tools("erp") as tools:
                    tool = {t.name: t for t in tools}["get_current_user"]
                    result = await tool.ainvoke({})
                name = json.loads(result[0]["text"])["data"]["full_name"]
                self._user = (connection, str(name).strip())
            return self._user[1]
        except Exception:
            return ""  # only used for the greeting; try again next time

    async def user_photo(self) -> tuple[bytes, str] | None:
        """The signed-in user's ERP picture and its type, or None."""
        try:
            connection = str(self.client("erp").connections)
            if self._photo[0] != connection:
                self._photo = (connection, await self._read_photo())
            return self._photo[1]
        except Exception:
            return None  # the page shows initials instead; try again next time

    async def _read_photo(self) -> tuple[bytes, str] | None:
        async with self.tools("erp") as found:
            tools = {t.name: t for t in found}

            async def data(tool: str, **args):
                result = await tools[tool].ainvoke(args)
                return json.loads(result[0]["text"])["data"]

            user = (await data("get_current_user"))["user"]
            path = ""
            # The picture is on the User record, or on the Employee record.
            for doctype, key, field in (
                ("User", "name", "user_image"),
                ("Employee", "user_id", "image"),
            ):
                try:
                    rows = await data(
                        "get_list", doctype=doctype, filters=[[key, "=", user]],
                        fields=[field], limit=1,
                    )
                    path = rows[0][field] or ""
                except Exception:
                    continue  # not every user may read both
                if path:
                    break
        erp_url = self.erp_url
        address = photo_address(erp_url, path) if path else ""
        return await self._download(erp_url, address) if address else None

    async def team_photo(self, employee_id: str) -> tuple[bytes, str] | None:
        """A colleague's ERP picture, as far as this user's ERP account may see it, or None."""
        try:
            connection = str(self.client("erp").connections)
            async with self._team_lock:  # the chart asks for everyone at once
                if self._team[0] != connection:
                    self._team = (connection, await self._read_pictures(), {})
            _, paths, fetched = self._team
            if employee_id not in fetched:
                erp_url = self.erp_url
                path = paths.get(employee_id)
                address = photo_address(erp_url, path) if path else ""
                fetched[employee_id] = await self._download(erp_url, address) if address else None
            return fetched[employee_id]
        except Exception:
            return None  # the page shows initials instead

    async def _read_pictures(self) -> dict[str, str]:
        """Employee ID -> where the picture is, read in one go."""
        async with self.tools("erp") as found:
            tool = {t.name: t for t in found}["get_list"]

            async def rows(doctype: str, fields: list[str]) -> list[dict]:
                result = await tool.ainvoke(
                    {"doctype": doctype, "fields": fields, "limit": PEOPLE_LIMIT}
                )
                return json.loads(result[0]["text"])["data"]

            employees = await rows("Employee", ["name", "user_id", "image"])
            try:  # the picture is on the Employee record, or on the User record
                records = await rows("User", ["name", "user_image"])
                users = {u["name"]: u["user_image"] for u in records}
            except Exception:
                users = {}  # not every user may read these
        return {
            e["name"]: path
            for e in employees
            if (path := e.get("image") or users.get(e.get("user_id")))
        }

    async def _download(self, erp_url: str, address: str) -> tuple[bytes, str] | None:
        token = self._oauth.access_token(erp_url) or self._config.erp()["token"]
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        async with httpx.AsyncClient(timeout=15, follow_redirects=False) as http:
            response = await http.get(address, headers=headers)
        kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
        # No SVG: it can carry scripts.
        if response.status_code != 200 or kind not in (
            "image/jpeg", "image/png", "image/gif", "image/webp"
        ):
            return None
        if len(response.content) > PHOTO_LIMIT:
            return None
        return response.content, kind

    async def all_tools(self, server: str) -> list[BaseTool]:
        async with self.session(server) as session:
            return await load_mcp_tools(session)

    @asynccontextmanager
    async def session(self, server: str) -> AsyncIterator[ClientSession]:
        async with self.client(server).session(server) as session:
            yield session

    @asynccontextmanager
    async def tools(self, server: str) -> AsyncIterator[list[BaseTool]]:
        """The tools that only read. In the ERP, those of them that the user ticked, or all.

        A tool that changes something is left out even if it is on the allow-list.
        """
        ticked = server == "erp" and not self._settings.tools_open
        allowed = self.allowed_erp_tools() if ticked else None
        async with self._open(
            server, lambda t: is_read_only(t) and (allowed is None or t.name in allowed)
        ) as tools:
            yield tools

    @asynccontextmanager
    async def every_tool(self, server: str) -> AsyncIterator[list[BaseTool]]:
        """Also those that send, change and delete, at once and without a card.

        The developer chose this for the trial. Only for the user's own chat: never for a
        colleague's question or a scheduled check, where the user is not there.
        """
        async with self._open(server, lambda t: True) as tools:
            yield tools

    @asynccontextmanager
    async def tools_for_actions(
        self, server: str, names: set[str]
    ) -> AsyncIterator[list[BaseTool]]:
        """For code that carries out what the user confirmed. Never give these to a model."""
        async with self._open(server, lambda t: t.name in names) as tools:
            yield tools


class UserMcpSources(McpSources):
    """One user's view, with a Teams sign-in of their own."""

    def __init__(
        self,
        settings: Settings,
        config: ConnectionConfig,
        oauth: ErpOAuth,
        store: TokenStore,
        user_id: str,
    ) -> None:
        super().__init__(settings, config, oauth)
        self._folder = user_folder(settings.data_dir / "teams_in_use", user_id)
        self._teams = TeamsFolder(self._folder, settings.teams_script(), store)

    @property
    def teams_signed_in(self) -> bool:
        return self._teams.signed_in

    def client(self, server: str) -> MultiServerMCPClient:
        client = super().client(server)
        if server == "teams":
            client.connections[server]["env"] = environment(self._folder)
        return client

    @asynccontextmanager
    async def session(self, server: str) -> AsyncIterator[ClientSession]:
        if server != "teams":
            async with super().session(server) as session:
                yield session
            return
        async with self._teams.open(), super().session(server) as session:
            yield session
