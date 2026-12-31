from assistant.infrastructure.agent.nodes.understand import meant
from assistant.infrastructure.agent.state import AgentState
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.sources.own_data import NAME as AUTOBOT


class RouteNode:
    """Chooses which connected sources the question needs."""

    def __init__(self, jev: JevRouter) -> None:
        self._jev = jev

    async def __call__(self, state: AgentState) -> AgentState:
        connected = state["connected"]
        if not self._jev.configured:
            return {"chosen": connected}
        # Whether the app's own records are needed is left to the supervisor.
        own = [s for s in connected if s == AUTOBOT]
        others = [s for s in connected if s != AUTOBOT]
        try:
            return {"chosen": [*await self._jev.choose(meant(state), others), *own]}
        except Exception as error:
            return {
                "chosen": connected,
                "warnings": [f"Jev routing failed, searched every source: {error}"],
            }
