import logging

from assistant.application.ports.memory import MemoryPort
from assistant.domain.errors import ForeignKnowledge
from assistant.domain.policies.knowledge import require_own
from assistant.infrastructure.agent.state import AgentState


class RecallNode:
    """Loads what the user has taught that could matter for this question.

    Knowledge enters the graph only here, so here it is checked whose it is, before any model
    sees it.
    """

    def __init__(self, memory: MemoryPort | None, user_id: str = "") -> None:
        self._memory = memory
        self._user_id = user_id

    async def __call__(self, state: AgentState) -> AgentState:
        if not self._memory or not self._memory.configured:
            return {"memories": [], "can_teach": False}
        # A follow-up such as "and last week?" says too little on its own to search with.
        asked = [m["content"] for m in state["messages"] if m["role"] == "user"][-2:]
        try:
            memories = await self._memory.recall("\n".join(asked))
            require_own(memories, self._user_id)
            return {"memories": memories}
        except ForeignKnowledge:
            logging.getLogger("assistant").error(
                "Knowledge of another identity was stopped for user %s", self._user_id
            )
            raise
        except Exception as error:
            return {
                "memories": [],
                "can_teach": False,
                "warnings": [f"What you taught me was not used for this answer. {error}"],
            }
