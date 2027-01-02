from collections.abc import Iterable

from assistant.domain.entities.memory import Memory
from assistant.domain.errors import ForeignKnowledge


def require_own(memories: Iterable[Memory], user_id: str) -> None:
    """The last check before knowledge reaches a model. It should never find anything."""
    if any(not user_id or memory.user_id != user_id for memory in memories):
        raise ForeignKnowledge(
            "This answer was stopped because it included data that isn't yours. "
            "Nothing was sent to the AI. Contact your administrator."
        )
