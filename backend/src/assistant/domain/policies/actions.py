"""What the assistant may ever change, and how. Decided here, never by a model."""

from datetime import timedelta

from assistant.domain.entities.action import Decision
from assistant.domain.errors import DomainError

# DocType -> decision -> name of the ERP's workflow action. Anything else is refused.
ALLOWED: dict[str, dict[Decision, str]] = {
    "Task": {"approve": "Completed", "reject": "Reject"},
    "Leave Application": {"approve": "Approve", "reject": "Reject"},
}
MAX_AT_ONCE = 20
VALID_FOR = timedelta(hours=24)
MAX_REASON = 300


def workflow_action(doctype: str, decision: str) -> str:
    try:
        return ALLOWED[doctype][decision]
    except KeyError:
        raise DomainError(f"To {decision} a {doctype} is not something I may do.") from None
