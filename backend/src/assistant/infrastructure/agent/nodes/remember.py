from dataclasses import replace

from assistant.application.ports.memory import MemoryPort
from assistant.domain.entities.memory import MemoryChange
from assistant.infrastructure.agent.state import AgentState


class RememberNode:
    """Carries out the memory changes the supervisor read from the user's own message."""

    def __init__(self, memory: MemoryPort | None) -> None:
        self._memory = memory

    async def __call__(self, state: AgentState) -> AgentState:
        learned: list[MemoryChange] = []
        warnings: list[str] = []
        for change in state["to_remember"]:
            try:
                if change.action == "forgotten":
                    await self._memory.delete(change.memory.id)
                elif change.action == "replaced":
                    memory = replace(change.memory, id=change.previous.id)
                    change = replace(change, memory=await self._memory.update(memory))
                else:
                    memory = replace(change.memory, origin="chat")
                    change = replace(change, memory=await self._memory.add(memory))
                learned.append(change)
            except Exception as error:
                warnings.append(f"Your memory was not changed. {error}")
        return {"learned": learned, "warnings": warnings}
