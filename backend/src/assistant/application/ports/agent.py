from collections.abc import AsyncIterator, Sequence
from typing import Protocol

from assistant.domain.entities.answer import Answer, AnswerEvent, Message
from assistant.domain.entities.note import Note


class AgentPort(Protocol):
    async def ask(
        self,
        question: str,
        history: list[Message],
        can_teach: bool = False,
        can_act: bool = False,
        can_follow_up: bool = False,
        can_ask_people: bool = False,
        mentions: Sequence[str] = (),
        notes: Sequence[Note] = (),
    ) -> Answer: ...

    def stream(
        self,
        question: str,
        history: list[Message],
        can_teach: bool = False,
        can_act: bool = False,
        can_follow_up: bool = False,
        can_ask_people: bool = False,
        mentions: Sequence[str] = (),
        notes: Sequence[Note] = (),
    ) -> AsyncIterator[AnswerEvent]:
        """Ends with the Answer. Closing it early stops the work.

        `can_teach` says whether this user may change what the assistant remembers, `can_act`
        whether they may be offered changes to confirm, `can_follow_up` whether they may be offered
        jobs that go on for days, `can_ask_people` whether other people's assistants may be asked
        for them, and `mentions` are the IDs of those picked with @. `notes` are about this chat and
        others, and only help to find out what the user means.
        The agent itself never changes or starts anything.
        """
        ...
