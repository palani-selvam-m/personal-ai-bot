from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Thumb = Literal["up", "down"]


@dataclass(frozen=True)
class Example:
    """A rated answer whose user agreed that it may become a test."""

    rating: Thumb
    question: str
    answer: str
    note: str
    tools: list[str]
    trace: str
    at: datetime
