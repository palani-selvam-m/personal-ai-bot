"""Connects adapters to ports."""

from dataclasses import dataclass, field, fields
from datetime import datetime
from functools import partial
from threading import Lock
from zoneinfo import ZoneInfo

from assistant.application.ports.actions import ActionStorePort
from assistant.application.ports.conversations import ConversationPort
from assistant.application.ports.jobs import JobStorePort
from assistant.application.ports.memory import MemoryPort
from assistant.application.use_cases.ask_agent import AskAgent
from assistant.application.use_cases.bot_requests import BotRequests
from assistant.application.use_cases.decide_actions import DecideActions
from assistant.application.use_cases.manage_jobs import ManageJobs
from assistant.application.use_cases.run_jobs import RunEveryonesJobs, RunJobs
from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.summarise import SummariseReplies
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.models.openai import embed
from assistant.infrastructure.org.team_chart import TeamChart
from assistant.infrastructure.persistence.actions import PostgresActions
from assistant.infrastructure.persistence.conversations import PostgresConversations
from assistant.infrastructure.persistence.database import Database, DbTokenStore
from assistant.infrastructure.persistence.feedback import FeedbackLog
from assistant.infrastructure.persistence.jobs import PostgresJobRegistry, PostgresJobs
from assistant.infrastructure.persistence.memories import PostgresMemories
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.persistence.request_store import SqliteRequestStore
from assistant.infrastructure.scheduler.runtime import Scheduler
from assistant.infrastructure.security.connection_config import (
    ConnectionConfig,
    UserConnectionConfig,
)
from assistant.infrastructure.security.sessions import Sessions
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.erp_actions import ErpActionRunner, ErpRecords
from assistant.infrastructure.sources.erp_oauth import ErpOAuth
from assistant.infrastructure.sources.gmail import Gmail
from assistant.infrastructure.sources.google_login import GoogleLogin
from assistant.infrastructure.sources.mcp import McpSources, UserMcpSources
from assistant.infrastructure.sources.microsoft import MicrosoftClient, MicrosoftLogin, Outlook
from assistant.infrastructure.sources.teams_auth import TeamsAuth
from assistant.infrastructure.sources.teams_messages import TeamsMessenger


@dataclass
class Assistant:
    """What one user asked, taught and started. Nothing in it reaches another user's."""

    memories: MemoryPort
    conversations: ConversationPort
    actions: ActionStorePort
    jobs: JobStorePort
    ask_agent: AskAgent
    decide_actions: DecideActions
    manage_jobs: ManageJobs
    run_jobs: RunJobs


@dataclass(kw_only=True)
class Workspace(Assistant):
    """One user's connections and assistant."""

    email: str
    gmail: Gmail
    mcp: McpSources
    teams: TeamsAuth
    erp_oauth: ErpOAuth
    config: ConnectionConfig
    outlook: Outlook | None = None  # only for signed-in users


@dataclass(kw_only=True)
class Container(Assistant):
    settings: Settings
    store: TokenStore
    database: Database  # sign-ins and connections: SQLite
    postgres: Postgres  # memory, chats, approvals and follow-ups
    scheduler: Scheduler
    # Records with no single user, such as who holds Teams.
    records: DbTokenStore
    config: ConnectionConfig
    sessions: Sessions
    login: GoogleLogin
    microsoft: MicrosoftClient
    microsoft_login: MicrosoftLogin
    jev: JevRouter
    # These and the inherited fields are not tied to a user: used by the CLI, and by the HTTP
    # routes while onboarding is off.
    gmail: Gmail
    erp_oauth: ErpOAuth
    mcp: McpSources
    teams: TeamsAuth
    request_store: SqliteRequestStore
    team_chart: TeamChart
    feedback: FeedbackLog
    # Pass a responder here when the bots are connected.
    bot_requests: BotRequests
    _workspaces: dict[str, Workspace] = field(default_factory=dict)
    _building: Lock = field(default_factory=Lock)

    def shared_workspace(self) -> Workspace:
        """The single user's connections, used while onboarding is off."""
        return Workspace(
            email="",
            gmail=self.gmail,
            mcp=self.mcp,
            teams=self.teams,
            erp_oauth=self.erp_oauth,
            config=self.config,
            **{f.name: getattr(self, f.name) for f in fields(Assistant)},
        )

    def workspace(self, email: str) -> Workspace:
        # Cached because sign-ins in progress are held in these objects. The page asks for several
        # things at once, and two copies would renew the same sign-in against each other.
        with self._building:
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
        assistant = build_assistant(
            settings, self.postgres, self.scheduler, self.jev, email, gmail, mcp, outlook
        )
        return Workspace(
            email=email,
            gmail=gmail,
            mcp=mcp,
            teams=TeamsAuth(mcp),
            erp_oauth=erp_oauth,
            config=config,
            outlook=outlook,
            **vars(assistant),
        )

    def jobs_of(self, owner: str) -> RunJobs | None:
        """For work in the background. Jobs from the other mode wait until it is back."""
        single = owner == self.settings.owner
        if self.settings.onboarding_enabled:
            return None if single else self.workspace(owner).run_jobs
        return self.run_jobs if single else None


def build_assistant(
    settings: Settings,
    postgres: Postgres,
    scheduler: Scheduler,
    jev: JevRouter,
    owner: str,
    gmail: Gmail,
    mcp: McpSources,
    outlook: Outlook | None = None,
) -> Assistant:
    memories = PostgresMemories(postgres, owner, partial(embed, settings))
    conversations = PostgresConversations(postgres, owner)
    actions = PostgresActions(postgres, owner)
    jobs = PostgresJobs(postgres, owner)
    zone = ZoneInfo(settings.timezone)
    agent = LangGraphAgent(settings, gmail, mcp, jev, memories, outlook)
    ask_agent = AskAgent(agent, conversations, actions, jobs)
    return Assistant(
        memories=memories,
        conversations=conversations,
        actions=actions,
        jobs=jobs,
        ask_agent=ask_agent,
        decide_actions=DecideActions(actions, ErpActionRunner(mcp)),
        manage_jobs=ManageJobs(jobs, scheduler, lambda: datetime.now(zone)),
        run_jobs=RunJobs(
            jobs,
            TeamsMessenger(mcp),
            ErpRecords(mcp),
            SummariseReplies(settings),
            ask_agent,
            conversations,
            zone,
        ),
    )


def build_container(settings: Settings | None = None) -> Container:
    settings = settings or Settings()
    store = TokenStore(settings.data_dir)
    config = ConnectionConfig(settings, store)
    jev = JevRouter(settings.typesafe_api_key, settings.jev_model)
    gmail = Gmail(settings, config, store)
    erp_oauth = ErpOAuth(store, settings.erp_redirect_uri)
    mcp = McpSources(settings, config, erp_oauth)
    microsoft = MicrosoftClient(settings)
    database = Database(settings.data_dir / "app.db")
    request_store = SqliteRequestStore(database)
    postgres = Postgres(settings.database_url)
    registry = PostgresJobRegistry(postgres)
    # The scheduler finds each job's owner in the container, which is made after it.
    everyones = RunEveryonesJobs(registry, lambda owner: container.jobs_of(owner))
    scheduler = Scheduler(settings, registry, everyones)
    assistant = build_assistant(settings, postgres, scheduler, jev, settings.owner, gmail, mcp)
    team_chart = TeamChart(settings.data_dir / "team_chart.json")
    container = Container(
        settings=settings,
        store=store,
        database=database,
        postgres=postgres,
        scheduler=scheduler,
        records=DbTokenStore(database, settings.data_dir),
        config=config,
        sessions=Sessions(store),
        login=GoogleLogin(settings, config),
        microsoft=microsoft,
        microsoft_login=MicrosoftLogin(microsoft),
        jev=jev,
        gmail=gmail,
        erp_oauth=erp_oauth,
        mcp=mcp,
        teams=TeamsAuth(mcp),
        request_store=request_store,
        feedback=FeedbackLog(settings.data_dir),
        team_chart=team_chart,
        bot_requests=BotRequests(team_chart, request_store),
        **vars(assistant),
    )
    return container
