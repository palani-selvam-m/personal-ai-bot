from dataclasses import dataclass, field

from assistant.domain.entities.action import Action
from assistant.domain.entities.change import Change
from assistant.domain.entities.job import Job
from assistant.domain.entities.memory import MemoryChange


@dataclass(frozen=True)
class Message:
    role: str  # "user" or "assistant"
    content: str


@dataclass(frozen=True)
class Source:
    """A record the assistant fetched. Built from tool results, never by the model.

    Of kind "colleague" it is a question that somebody else's assistant was asked, word for word.
    Of kind "timeline" it leads to the way a question took: `detail` is the ID of its follow-up.
    """

    kind: str  # "gmail", "outlook", "erp", "teams", "colleague" or "timeline"
    title: str
    detail: str = ""
    url: str = ""


@dataclass(frozen=True)
class Answer:
    text: str
    tools_used: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    learned: list[MemoryChange] = field(default_factory=list)
    playbook: str = ""  # title of the taught procedure it followed
    actions: list[Action] = field(default_factory=list)  # suggested, for the user to confirm
    jobs: list[Job] = field(default_factory=list)  # prepared, for the user to start
    sources: list[Source] = field(default_factory=list)  # records fetched for it
    failed: list[str] = field(default_factory=list)  # sources that could not be read
    changes: list[Change] = field(default_factory=list)  # wait for the user's click
    # What it was made from, to check it by. Never sent to a page, and never to anyone else.
    evidence: list[str] = field(default_factory=list, repr=False)
    unproven: list[str] = field(default_factory=list)  # facts that no record supports
    trace: str = ""  # the record of how it was made, which a rating points to
    asks: bool = False  # it needs something from the user first, so nothing goes on by itself


# What happens on the way to an Answer. The Answer comes last and holds the full text.


@dataclass(frozen=True)
class Progress:
    text: str  # names sources only, never what was searched for or found


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class TextReset:
    """The text so far was not the answer: discard it."""


AnswerEvent = Progress | TextDelta | TextReset | Answer
