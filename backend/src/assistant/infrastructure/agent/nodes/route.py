from assistant.infrastructure.agent.state import AgentState
from assistant.infrastructure.models.jev import JevRouter


class RouteNode:
    """Chooses which connected sources the question needs."""

    def __init__(self, jev: JevRouter) -> None:
        self._jev = jev

    async def __call__(self, state: AgentState) -> AgentState:
        connected = state["connected"]
        if not self._jev.configured:
            return {"chosen": connected}
        try:
            return {"chosen": await self._jev.choose(state["messages"][-1]["content"], connected)}
        except Exception as error:
            return {
                "chosen": connected,
                "warnings": [f"Jev routing failed, searched every source: {error}"],
            }
