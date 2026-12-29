from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Decision = Literal["approve", "reject"]
Status = Literal["waiting", "running", "done", "failed", "unknown", "dismissed", "expired"]


@dataclass(frozen=True)
class Action:
    """A change to one ERP record that the assistant suggests and only the user can confirm.

    Everything but `reason` and `needs_attention` was read from the ERP, not written by the model.
    """

    doctype: str
    record: str
    decision: Decision
    title: str
    person: str
    from_state: str
    to_state: str
    modified: str  # when the record last changed; a later change makes the suggestion void
    reason: str
    needs_attention: bool = False
    status: Status = "waiting"
    result: str = ""  # what came of it, for the user
    id: str = ""
    created_at: datetime | None = None
    decided_at: datetime | None = None
    conversation_id: str = ""  # the chat it was suggested in, when it is listed


@dataclass(frozen=True)
class Outcome:
    status: Literal["done", "failed", "unknown"]  # failed: certainly nothing was changed by us
    result: str
