from collections.abc import Mapping
from typing import Protocol

from assistant.application.ports.actions import ActionStorePort


class ChangeStorePort(ActionStorePort, Protocol):
    """The same for any other change that waits: claimed once, finished once."""

    async def reword(self, change_id: str, text: str) -> None:
        """Keeps the owner's own wording of a message that still waits."""
        ...


class RulesPort(Protocol):
    """What one user lets their own bot do."""

    @property
    def configured(self) -> bool: ...

    async def chosen(self) -> dict[tuple[str, str], str]:
        """By connector and kind. Only what they chose themselves."""
        ...

    async def choose(self, connector: str, choices: Mapping[str, str]) -> None:
        """By kind, all of them or none."""
        ...
