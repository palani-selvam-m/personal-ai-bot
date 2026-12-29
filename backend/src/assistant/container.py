"""Connects adapters to ports."""

from dataclasses import dataclass

from assistant.application.use_cases.ask_agent import AskAgent
from assistant.config import Settings
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.security.connection_config import ConnectionConfig
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.erp_oauth import ErpOAuth
from assistant.infrastructure.sources.gmail import Gmail
from assistant.infrastructure.sources.mcp import McpSources
from assistant.infrastructure.sources.teams_auth import TeamsAuth


@dataclass
class Container:
    settings: Settings
    gmail: Gmail
    mcp: McpSources
    config: ConnectionConfig
    teams: TeamsAuth
    erp_oauth: ErpOAuth
    ask_agent: AskAgent


def build_container(settings: Settings | None = None) -> Container:
    settings = settings or Settings()
    store = TokenStore(settings.data_dir)
    config = ConnectionConfig(settings, store)
    gmail = Gmail(settings, config, store)
    erp_oauth = ErpOAuth(store, settings.erp_redirect_uri)
    mcp = McpSources(settings, config, erp_oauth)
    jev = JevRouter(settings.typesafe_api_key, settings.jev_model)
    agent = LangGraphAgent(settings, gmail, mcp, jev)
    return Container(settings, gmail, mcp, config, TeamsAuth(mcp), erp_oauth, AskAgent(agent))
