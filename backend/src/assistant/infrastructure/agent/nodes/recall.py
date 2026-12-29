from assistant.application.ports.memory import MemoryPort
from assistant.infrastructure.agent.state import AgentState


class RecallNode:
    """Loads what the user has taught that could matter for this question."""

    def __init__(self, memory: MemoryPort | None) -> None:
        self._memory = memory

    async def __call__(self, state: AgentState) -> AgentState:
        if not self._memory or not self._memory.configured:
            return {"memories": [], "can_teach": False}
        # A follow-up such as "and last week?" says too little on its own to search with.
        asked = [m["content"] for m in state["messages"] if m["role"] == "user"][-2:]
        try:
            return {"memories": await self._memory.recall("\n".join(asked))}
        except Exception as error:
            return {
                "memories": [],
                "can_teach": False,
                "warnings": [f"What you taught me was not used for this answer. {error}"],
            }
