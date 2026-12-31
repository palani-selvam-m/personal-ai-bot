from assistant.application.use_cases.decide_actions import DecideActions
from assistant.domain.entities.change import Change
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import MAX_TEXT
from assistant.domain.policies.control import MAX_HELD


class DecideChanges(DecideActions):
    """The same for everything else a bot wanted to do and may not without a click."""

    most = MAX_HELD

    async def confirm(self, ids: list[str], texts: dict[str, str] | None = None) -> list[Change]:
        """`texts` has what the owner changed in a message. Nothing else of it can be changed."""
        for change_id, text in (texts or {}).items():
            if change_id not in ids:
                continue
            if not text.strip() or len(text) > MAX_TEXT:
                raise DomainError(f"A message needs a text of at most {MAX_TEXT} characters.")
            await self._store.reword(change_id, text.strip())
        return await super().confirm(ids)

    @staticmethod
    def _called(change: Change) -> str:
        return change.tool
