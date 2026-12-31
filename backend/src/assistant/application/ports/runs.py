from typing import Protocol

from assistant.domain.entities.run import Run


class RunStorePort(Protocol):
    """The questions of one user that are being answered. Only while they are: the finished answer
    is kept with the chat."""

    @property
    def configured(self) -> bool: ...

    async def add(self, run: Run) -> None: ...

    async def remove(self, run_id: str) -> None: ...

    async def left(self) -> list[Run]:
        """All there are. Those that nobody works on were cut off when the app stopped."""
