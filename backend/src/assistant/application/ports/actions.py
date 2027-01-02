from collections.abc import AsyncIterator
from typing import Protocol

from assistant.domain.entities.action import Action, Outcome


class ActionStorePort(Protocol):
    """One user's suggested actions, and the record of what became of them."""

    @property
    def configured(self) -> bool: ...

    async def add(self, actions: list[Action]) -> list[Action]:
        """Keeps new suggestions. Older ones waiting for the same records are dropped."""
        ...

    async def recent(self) -> list[Action]: ...

    async def get(self, ids: list[str]) -> list[Action]: ...

    async def claim(self, ids: list[str]) -> list[Action]:
        """Marks those still waiting as running and returns them. Each can be claimed once."""
        ...

    async def finish(self, action_id: str, outcome: Outcome) -> None: ...

    async def dismiss(self, ids: list[str]) -> None: ...

    async def settle(self, ids: list[str], result: str) -> None:
        """The user looked there: those of which nobody knew are done."""
        ...

    async def reopen(self, ids: list[str]) -> None:
        """Those that failed or that nobody knew about wait for a click again, as if new."""
        ...


class ActionRunnerPort(Protocol):
    def run(self, actions: list[Action]) -> AsyncIterator[tuple[Action, Outcome]]:
        """Carries out confirmed actions one after another. Never raises, never tries twice."""
        ...
