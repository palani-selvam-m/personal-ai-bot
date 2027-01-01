from typing import Protocol

from assistant.domain.entities.run import Queued


class QueuePort(Protocol):
    """What one user wrote while an answer was being made, for each chat in its order."""

    @property
    def configured(self) -> bool: ...

    async def waiting(self, conversation_id: str) -> list[Queued]: ...

    async def add(self, queued: Queued) -> None:
        """At the end. One that is there already stays as it is."""

    async def reword(self, queued: Queued) -> bool:
        """False, here and below: it no longer waits."""

    async def remove(self, conversation_id: str, queued_id: str) -> bool: ...

    async def put_first(self, conversation_id: str, queued_id: str) -> bool: ...

    async def take(self, conversation_id: str, queued_id: str) -> bool:
        """It is asked from now on: it leaves the queue and is noted as being answered, both or
        neither, so that a crash in between can neither lose it nor ask it twice."""
