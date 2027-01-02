"""One step of a question along the team chart: whose bot asks whose."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from assistant.domain.entities.timeline import Step

LegStatus = Literal[
    "new", "passed", "waiting", "done", "declined", "refused", "not_connected", "failed",
    "expired", "withdrawn",
]  # fmt: skip
OPEN = ("new", "passed", "waiting")


@dataclass(frozen=True)
class Leg:
    id: str
    root: str
    parent: str  # "" for the first, which has the asker on both sides
    requester: str
    owner: str
    question: str  # in the asker's own words, on every step
    expires_at: datetime
    about: list[str] = field(default_factory=list)  # people further down. Empty: the owner
    direct: bool = False
    wanted: str = ""  # the question with what was answered before it came here marked
    answer: str = ""  # what this bot or its owner said, with where it comes from
    summary: str = ""  # the report, where more than one answer came back
    note: str = ""
    status: LegStatus = "new"
    attempts: int = 0
    trace: str = ""
    trail: list[Step] = field(default_factory=list)  # what this bot did with it
    notice: bool = False  # a message to confirm: no bot answers it, only its user
    team: bool = False  # a lead's: asks all of `about`, the lead too if they are in it

    @property
    def open(self) -> bool:
        return self.status in OPEN

    @property
    def is_root(self) -> bool:
        return not self.parent

    @property
    def is_top(self) -> bool:
        """Right below the asker."""
        return self.parent == self.root
