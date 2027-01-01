from typing import Protocol

from assistant.domain.entities.rating import Thumb


class RatingPort(Protocol):
    @property
    def configured(self) -> bool: ...

    async def rate(self, trace: str, rating: Thumb, tools: list[str]) -> None:
        """Which answer, and what the user thinks of it. No text is kept."""

    async def allow(self, trace: str, note: str = "") -> None:
        """The user agrees that this question and answer may become a test."""

    async def take_back(self, trace: str) -> None:
        """No longer. The copied texts go, and the rating stays."""
