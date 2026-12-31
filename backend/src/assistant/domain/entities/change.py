from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from assistant.domain.entities.action import Status


@dataclass(frozen=True)
class Change:
    """One use of a tool that waits for its owner's click. Exactly this is carried out, once.

    The model chose the tool and its arguments. What the card says about them was looked up by code.
    """

    connector: str
    tool: str
    args: dict[str, Any]  # without `text`
    kind: str
    title: str
    place: str = ""  # the chat with its people, or the record
    details: list[list[str]] = field(default_factory=list)  # pairs of a name and a value
    text: str = ""  # the message: the only part its owner may still edit
    checked: bool = True  # False: the chat or record could not be looked up
    before: str = ""  # when the record last changed; a later change makes this void
    status: Status = "waiting"
    result: str = ""
    id: str = ""
    created_at: datetime | None = None
    decided_at: datetime | None = None
    conversation_id: str = ""  # the chat it came up in, when it is listed
