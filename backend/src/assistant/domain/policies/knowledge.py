from collections.abc import Iterable

from assistant.domain.entities.memory import Memory
from assistant.domain.errors import ForeignKnowledge


def require_own(memories: Iterable[Memory], user_id: str) -> None:
    """The last check before knowledge reaches a model. It should never find anything."""
    if any(not user_id or memory.user_id != user_id for memory in memories):
        raise ForeignKnowledge(
            "The answer was stopped, because something that is not yours turned up. "
            "Nothing was sent to the AI. Tell the person who runs this app."
        )
