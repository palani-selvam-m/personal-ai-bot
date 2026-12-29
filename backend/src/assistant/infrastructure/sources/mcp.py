from collections.abc import Callable

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient

from assistant.config import Settings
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


class McpSources:
    def __init__(self, settings: Settings, config: ConnectionConfig, oauth: ErpOAuth) -> None:
        self._settings = settings
        self._config = config
        self._oauth = oauth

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

    async def tools(self, server: str) -> list[BaseTool]:
        """Only the allow-listed tools are ever exposed to the model."""
        allowed = self.allowed_names(server)
        tools = [t for t in await self.all_tools(server) if t.name in allowed]
        for item in tools:
            item.handle_tool_error = True
        return tools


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
