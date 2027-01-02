"""Who is signed in to the ERP, by its own account and Employee record."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from langchain_core.tools import BaseTool

from assistant.config import Settings
from assistant.domain.entities.identity import Employee
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.connection_config import ConnectionConfig
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.erp_actions import call
from assistant.infrastructure.sources.erp_oauth import ErpOAuth
from assistant.infrastructure.sources.mcp import McpSources

LOOKUPS = {"get_current_user", "get_list"}
WAITS = 900  # seconds for someone to sign in on the ERP's page
FIELDS = ["name", "employee_name", "status", "user_id", "designation"]


async def employee_record(tools: dict[str, BaseTool]) -> tuple[str, dict | None]:
    """The ERP user, and their own Employee record. Someone who came back has an old one too."""
    user = (await call(tools, "get_current_user"))["user"]
    rows = await call(
        tools,
        "get_list",
        doctype="Employee",
        filters={"user_id": user},
        fields=FIELDS,
        limit=5,
    )
    rows = [r for r in rows or [] if (r.get("user_id") or "").lower() == user.lower()]
    active = [r for r in rows if r.get("status") == "Active"]
    if len(active) > 1:
        raise DomainError("The ERP has several active employee records for this account.")
    return user, next(iter(active or rows), None)


async def read_employee(mcp: McpSources) -> Employee | None:
    async with mcp.tools_for_actions("erp", LOOKUPS) as found:
        user, row = await employee_record({tool.name: tool for tool in found})
    if row is None:
        return None
    name = (row.get("employee_name") or "").strip()
    return Employee(row["name"], user.lower(), name, row.get("status") == "Active")


class HeldTokens(TokenStore):
    """Keeps an ERP sign-in in memory until it is known whose it is.

    Only the app's own registration with the ERP is shared, and that says nothing about anyone.
    """

    def __init__(self, app: TokenStore) -> None:
        self._app = app
        self._held: dict[str, dict] = {}

    def save(self, name: str, value: dict) -> None:
        self._held[name] = value
        if name == "erp_client":
            self._app.save(name, value)

    def load(self, name: str, fresh: bool = False) -> dict | None:
        if name not in self._held and name == "erp_client":
            return self._app.load(name, fresh)
        return self._held.get(name)

    def delete(self, name: str) -> None:
        self._held.pop(name, None)


@dataclass(frozen=True)
class Attempt:
    oauth: ErpOAuth
    tokens: HeldTokens
    until: float


class ErpSignIn:
    """An ERP sign-in that is only kept once the caller has seen whose account it is."""

    def __init__(
        self,
        settings: Settings,
        config: ConnectionConfig,
        app: TokenStore,
        read: Callable = read_employee,
    ) -> None:
        self._settings = settings
        self._config = config
        self._app = app
        self._read = read
        self._attempts: dict[str, Attempt] = {}

    def start(self) -> tuple[str, str]:
        """The ERP's page, and the state that identifies this attempt."""
        url = self._config.erp()["url"]
        if not url:
            raise DomainError("The ERP address is missing. Set ERP_MCP_URL in .env.")
        tokens = HeldTokens(self._app)
        settings = self._settings
        oauth = ErpOAuth(tokens, settings.erp_redirect_uri, client=settings.erp_client)
        address = oauth.start(url)
        state = parse_qs(urlsplit(address).query)["state"][0]
        now = time.monotonic()
        self._attempts = {s: a for s, a in self._attempts.items() if a.until > now}
        self._attempts[state] = Attempt(oauth, tokens, now + WAITS)
        return address, state

    def finish(self, state: str, code: str) -> Attempt:
        attempt = self._attempts.pop(state, None)
        if attempt is None or attempt.until < time.monotonic():
            raise DomainError("This sign-in link has expired. Please start again.")
        attempt.oauth.finish(state, code)
        return attempt

    async def employee(self, attempt: Attempt) -> Employee | None:
        settings = self._settings.model_copy(update={"erp_mcp_token": "", "erp_mcp_command": ""})
        return await self._read(McpSources(settings, self._config, attempt.oauth))

    @staticmethod
    def keep(attempt: Attempt, store: TokenStore) -> None:
        for name in ("erp_client", "erp_token"):
            if value := attempt.tokens.load(name):
                store.save(name, value)
