"""Telling a user's open pages at once what has changed, so that they need not keep asking."""

from dataclasses import dataclass
from typing import Literal, Protocol

from assistant.domain.entities.answer import AnswerEvent
from assistant.domain.entities.run import Run

Topic = Literal[
    "jobs", "requests", "actions", "chats", "memories", "connections", "arrivals", "bots",
    "queue", "activity",
]


@dataclass(frozen=True)
class RunPart:
    run_id: str
    event: AnswerEvent


class LivePort(Protocol):
    def changed(self, user_id: str, topic: Topic) -> None:
        """Only that something changed, never what: the pages read it by the usual way, with its
        rules. Call it when it has been saved, and never from something that only reads."""

    def everyone(self, topic: Topic) -> None:
        """The same for all open pages, for what concerns everyone."""

    def run(self, user_id: str, part: RunPart | Run) -> None:
        """More of an answer that is being made for this user, or how all of it stands."""


class Silent:
    """For where nobody listens: the command line and tests."""

    def changed(self, user_id: str, topic: Topic) -> None:
        pass

    def everyone(self, topic: Topic) -> None:
        pass

    def run(self, user_id: str, part: RunPart | Run) -> None:
        pass


SILENT = Silent()
