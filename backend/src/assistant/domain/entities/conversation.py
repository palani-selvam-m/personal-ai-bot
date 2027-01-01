from dataclasses import dataclass, field
from datetime import datetime

from assistant.domain.entities.answer import Source


@dataclass(frozen=True)
class Conversation:
    id: str
    title: str
    updated_at: datetime


@dataclass(frozen=True)
class SavedMessage:
    role: str  # "user" or "assistant"
    content: str
    tools_used: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)  # IDs of those suggested with it
    jobs: list[str] = field(default_factory=list)  # the same for follow-ups
    sources: list[Source] = field(default_factory=list)  # records fetched for it
    changes: list[str] = field(default_factory=list)  # IDs of those that waited for a click
    trace: str = ""  # the record of how it was made
    rating: str = ""  # what the user thought of it: up, down or nothing
    example: bool = False  # the user agreed that it may become a test
