from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal

from assistant.domain.entities.answer import Answer

RunStatus = Literal["running", "done", "failed", "stopped", "interrupted"]


@dataclass(frozen=True)
class Queued:
    """Written while an answer was being made in the same chat. It is asked when its turn comes."""

    id: str  # also that of its run later
    conversation_id: str
    question: str
    mentions: tuple[str, ...] = ()  # IDs of people picked with @


@dataclass
class Run:
    """An answer being made, or one that has just ended. It does not depend on an open page."""

    id: str
    conversation_id: str
    question: str
    created_at: datetime
    status: RunStatus = "running"
    steps: list[str] = field(default_factory=list)
    text: str = ""  # as far as it is written
    answer: Answer | None = None
    problem: str = ""

    def as_it_stands(self) -> "Run":
        """A copy, which does not grow with it."""
        return replace(self, steps=list(self.steps))
