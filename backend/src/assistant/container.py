"""Connects adapters to ports."""

from dataclasses import dataclass
from datetime import datetime
from functools import partial
from zoneinfo import ZoneInfo

from assistant.application.ports.actions import ActionStorePort
from assistant.application.ports.conversations import ConversationPort
from assistant.application.ports.jobs import JobStorePort
from assistant.application.ports.memory import MemoryPort
from assistant.application.use_cases.ask_agent import AskAgent
from assistant.application.use_cases.decide_actions import DecideActions
from assistant.application.use_cases.manage_jobs import ManageJobs
from assistant.application.use_cases.run_jobs import RunJobs
from assistant.config import Settings
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.summarise import SummariseReplies
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.models.openai import embed
from assistant.infrastructure.persistence.actions import PostgresActions
from assistant.infrastructure.persistence.conversations import PostgresConversations
from assistant.infrastructure.persistence.database import Database
from assistant.infrastructure.persistence.jobs import PostgresJobs
from assistant.infrastructure.persistence.memories import PostgresMemories
from assistant.infrastructure.scheduler.runtime import Scheduler
from assistant.infrastructure.security.connection_config import ConnectionConfig
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.erp_actions import ErpActionRunner, ErpRecords
from assistant.infrastructure.sources.erp_oauth import ErpOAuth
from assistant.infrastructure.sources.gmail import Gmail
from assistant.infrastructure.sources.mcp import McpSources
from assistant.infrastructure.sources.teams_auth import TeamsAuth
from assistant.infrastructure.sources.teams_messages import TeamsMessenger


@dataclass
class Container:
    settings: Settings
    gmail: Gmail
    mcp: McpSources
    config: ConnectionConfig
    teams: TeamsAuth
    erp_oauth: ErpOAuth
    database: Database
    memories: MemoryPort
    conversations: ConversationPort
    actions: ActionStorePort
    jobs: JobStorePort
    scheduler: Scheduler
    ask_agent: AskAgent
    decide_actions: DecideActions
    manage_jobs: ManageJobs


def build_container(settings: Settings | None = None) -> Container:
    settings = settings or Settings()
    store = TokenStore(settings.data_dir)
    config = ConnectionConfig(settings, store)
    gmail = Gmail(settings, config, store)
    erp_oauth = ErpOAuth(store, settings.erp_redirect_uri)
    mcp = McpSources(settings, config, erp_oauth)
    jev = JevRouter(settings.typesafe_api_key, settings.jev_model)
    database = Database(settings.database_url)
    memories = PostgresMemories(database, settings.owner, partial(embed, settings))
    conversations = PostgresConversations(database, settings.owner)
    actions = PostgresActions(database, settings.owner)
    agent = LangGraphAgent(settings, gmail, mcp, jev, memories)
    jobs = PostgresJobs(database, settings.owner)
    zone = ZoneInfo(settings.timezone)
    ask_agent = AskAgent(agent, conversations, actions, jobs)
    run_jobs = RunJobs(
        jobs,
        TeamsMessenger(mcp),
        ErpRecords(mcp),
        SummariseReplies(settings),
        ask_agent,
        conversations,
        zone,
    )
    scheduler = Scheduler(settings, jobs, run_jobs)
    return Container(
        settings=settings,
        gmail=gmail,
        mcp=mcp,
        config=config,
        teams=TeamsAuth(mcp),
        erp_oauth=erp_oauth,
        database=database,
        memories=memories,
        conversations=conversations,
        actions=actions,
        jobs=jobs,
        scheduler=scheduler,
        ask_agent=ask_agent,
        manage_jobs=ManageJobs(jobs, scheduler, lambda: datetime.now(zone)),
        decide_actions=DecideActions(actions, ErpActionRunner(mcp)),
    )
