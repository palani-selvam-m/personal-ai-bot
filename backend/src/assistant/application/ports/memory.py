from typing import Protocol

from assistant.domain.entities.memory import Memory


class MemoryPort(Protocol):
    """What one user taught the assistant. Implementations only ever touch that user's own."""

    @property
    def configured(self) -> bool: ...

    async def recall(self, question: str) -> list[Memory]:
        """Every rule, and the facts and playbooks closest to the question. Only active ones."""
        ...

    async def all(self) -> list[Memory]: ...

    async def add(self, memory: Memory) -> Memory: ...

    async def update(self, memory: Memory) -> Memory:
        """Changes what it says, not whether it is active or where it came from."""
        ...

    async def switch(self, memory_id: str, active: bool) -> None: ...

    async def delete(self, memory_id: str) -> None: ...
