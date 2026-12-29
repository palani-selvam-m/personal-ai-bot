"""Connects adapters to ports."""

from dataclasses import dataclass, field

from assistant.application.use_cases.ask_agent import AskAgent
from assistant.application.use_cases.bot_requests import BotRequests
from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.org.sample_directory import SampleDirectory
from assistant.infrastructure.persistence.database import Database, DbTokenStore
from assistant.infrastructure.persistence.request_store import SqliteRequestStore
from assistant.infrastructure.security.connection_config import (
    ConnectionConfig,
    UserConnectionConfig,
)
from assistant.infrastructure.security.sessions import Sessions
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.erp_oauth import ErpOAuth
from assistant.infrastructure.sources.gmail import Gmail
from assistant.infrastructure.sources.google_login import GoogleLogin
from assistant.infrastructure.sources.mcp import McpSources, UserMcpSources
from assistant.infrastructure.sources.microsoft import MicrosoftClient, MicrosoftLogin, Outlook
from assistant.infrastructure.sources.teams_auth import TeamsAuth


@dataclass
class Workspace:
    """One signed-in user's connections and agent."""

    email: str
    gmail: Gmail
    mcp: McpSources
    teams: TeamsAuth
    erp_oauth: ErpOAuth
    config: ConnectionConfig
    ask_agent: AskAgent
    outlook: Outlook | None = None  # only for signed-in users


@dataclass
class Container:
    settings: Settings
    store: TokenStore
    database: Database
    # Records with no single user, such as who holds Teams.
    records: DbTokenStore
    config: ConnectionConfig
    sessions: Sessions
    login: GoogleLogin
    microsoft: MicrosoftClient
    microsoft_login: MicrosoftLogin
    jev: JevRouter
    # Not tied to a user: used by the CLI, and by the HTTP routes while onboarding is off.
    gmail: Gmail
    erp_oauth: ErpOAuth
    mcp: McpSources
    teams: TeamsAuth
    ask_agent: AskAgent
    request_store: SqliteRequestStore
    # Pass a responder here when the bots are connected.
    bot_requests: BotRequests
    _workspaces: dict[str, Workspace] = field(default_factory=dict)

    def shared_workspace(self) -> Workspace:
        """The single user's connections, used while onboarding is off."""
        return Workspace(
            "",
            self.gmail,
            self.mcp,
            self.teams,
            self.erp_oauth,
            self.config,
            self.ask_agent,
        )

    def workspace(self, email: str) -> Workspace:
        # Cached because sign-ins in progress are held in these objects.
        if email not in self._workspaces:
            self._workspaces[email] = self._build_workspace(email)
        return self._workspaces[email]

    def teams_owner(self) -> str:
        return (self.records.load("teams_owner") or {}).get("email", "")

    async def claim_teams(self, workspace: Workspace) -> None:
        owner = self.teams_owner()
        if owner == workspace.email:
            return
        if owner:
            raise DomainError("Teams is already connected by another user of this computer.")
        self.records.save("teams_owner", {"email": workspace.email})
        if "teams" in workspace.mcp.configured:
            await workspace.teams.logout()  # never inherit an earlier sign-in

    def release_teams(self) -> None:
        self.records.delete("teams_owner")

    def _build_workspace(self, email: str) -> Workspace:
        store = DbTokenStore(self.database, self.settings.data_dir, email)
        settings = self.settings.model_copy(update={"erp_mcp_token": "", "erp_mcp_command": ""})
        config = UserConnectionConfig(self.settings, self.store)
        gmail = Gmail(settings, config, store)
        erp_oauth = ErpOAuth(store, settings.erp_redirect_uri)
        mcp = UserMcpSources(settings, config, erp_oauth, lambda: self.teams_owner() == email)
        outlook = Outlook(self.microsoft, store)
        agent = LangGraphAgent(settings, gmail, mcp, self.jev, outlook)
        return Workspace(
            email, gmail, mcp, TeamsAuth(mcp), erp_oauth, config, AskAgent(agent), outlook
        )


def build_container(settings: Settings | None = None) -> Container:
    settings = settings or Settings()
    store = TokenStore(settings.data_dir)
    config = ConnectionConfig(settings, store)
    jev = JevRouter(settings.typesafe_api_key, settings.jev_model)
    gmail = Gmail(settings, config, store)
    erp_oauth = ErpOAuth(store, settings.erp_redirect_uri)
    mcp = McpSources(settings, config, erp_oauth)
    agent = LangGraphAgent(settings, gmail, mcp, jev)
    microsoft = MicrosoftClient(settings)
    database = Database(settings.data_dir / "app.db")
    request_store = SqliteRequestStore(database)
    return Container(
        settings,
        store,
        database,
        DbTokenStore(database, settings.data_dir),
        config,
        Sessions(store),
        GoogleLogin(settings, config),
        microsoft,
        MicrosoftLogin(microsoft),
        jev,
        gmail,
        erp_oauth,
        mcp,
        TeamsAuth(mcp),
        AskAgent(agent),
        request_store,
        BotRequests(SampleDirectory(), request_store),
    )
