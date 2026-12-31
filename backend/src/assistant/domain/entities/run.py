from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal

from assistant.domain.entities.answer import Answer

RunStatus = Literal["running", "done", "failed", "stopped", "interrupted"]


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
