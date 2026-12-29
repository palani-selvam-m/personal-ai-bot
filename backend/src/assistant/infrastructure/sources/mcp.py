import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.connection_config import ConnectionConfig
from assistant.infrastructure.sources.erp_oauth import ErpOAuth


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


def is_read_only(tool: BaseTool) -> bool:
    """What the server says about its tool. One that says nothing counts as changing data."""
    return bool((tool.metadata or {}).get("readOnlyHint"))


class McpSources:
    def __init__(self, settings: Settings, config: ConnectionConfig, oauth: ErpOAuth) -> None:
        self._settings = settings
        self._config = config
        self._oauth = oauth
        self._connections: set[asyncio.Task] = set()

    @property
    def configured(self) -> list[str]:
        return list(server_configs(self._settings, self._config))

    def allowed_names(self, server: str) -> set[str]:
        if server == "erp":
            return set(self._config.erp()["allowed"])
        raw = self._settings.teams_mcp_allowed_tools
        return {name.strip() for name in raw.split(",") if name.strip()}

    def client(self, server: str) -> MultiServerMCPClient:
        configs = server_configs(self._settings, self._config)
        if server == "erp" and "url" in configs["erp"]:
            token = self._oauth.access_token(configs["erp"]["url"])
            if token:
                configs["erp"]["headers"] = {"Authorization": f"Bearer {token}"}
        return MultiServerMCPClient({server: configs[server]})

    async def all_tools(self, server: str) -> list[BaseTool]:
        return await self.client(server).get_tools()

    @asynccontextmanager
    async def tools(self, server: str) -> AsyncIterator[list[BaseTool]]:
        """The tools for the model: allowed by the user, and only those that read.

        A tool that changes something is left out even if it is on the allow-list.
        """
        allowed = self.allowed_names(server)
        async with self._open(server, lambda t: t.name in allowed and is_read_only(t)) as tools:
            yield tools

    @asynccontextmanager
    async def tools_for_actions(
        self, server: str, names: set[str]
    ) -> AsyncIterator[list[BaseTool]]:
        """For code that carries out what the user confirmed. Never give these to a model."""
        async with self._open(server, lambda t: t.name in names) as tools:
            yield tools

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
            yield await ready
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
            async with self.client(server).session(server) as session:
                tools = [t for t in await load_mcp_tools(session) if wanted(t)]
                for item in tools:
                    item.handle_tool_error = True
                if not ready.done():
                    ready.set_result(tools)
                await finished.wait()
        except Exception as error:
            if ready.done():
                logging.getLogger("assistant").warning("Closing %s: %s", server, error)
            else:
                ready.set_exception(error)


class UserMcpSources(McpSources):
    """One user's view. The local Teams MCP holds one account, so only its owner sees it."""

    def __init__(
        self,
        settings: Settings,
        config: ConnectionConfig,
        oauth: ErpOAuth,
        owns_teams: Callable[[], bool],
    ) -> None:
        super().__init__(settings, config, oauth)
        self._owns_teams = owns_teams

    @property
    def configured(self) -> list[str]:
        return [name for name in super().configured if name != "teams" or self._owns_teams()]

    def client(self, server: str) -> MultiServerMCPClient:
        # Also for work in the background, such as follow-ups: the connector does not know whose
        # messages it reads or in whose name it sends.
        if server == "teams" and not self._owns_teams():
            raise DomainError("Teams is not connected by this user.")
        return super().client(server)
