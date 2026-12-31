from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Note:
    """What was said about one matter in a chat, kept longer than the chat itself.

    Written by a model, so it only helps to find out what the user means. It is no instruction, and
    what it says about records has to be looked up again.
    """

    title: str
    text: str
    id: str = ""
    user_id: str = ""  # whose it is; set by the store, from the row itself
    conversation_id: str = ""  # empty once that chat is deleted
    updated_at: datetime | None = None
