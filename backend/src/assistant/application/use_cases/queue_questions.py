"""One question after the other in each chat. What is written meanwhile waits for its turn.

Nothing here needs an open page. The queue only goes on by itself after an answer. When something
came in between (Stop, a failure, a question to the user, a restart), what was written before may no
longer fit, and each answer costs AI calls: then it waits for the user.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Literal

from assistant.application.ports.live import LivePort
from assistant.application.ports.queue import QueuePort
from assistant.application.ports.runs import RunStorePort
from assistant.application.use_cases.run_answers import AT_ONCE, RunAnswers
from assistant.domain.entities.answer import AnswerEvent
from assistant.domain.entities.run import Queued, Run
from assistant.domain.errors import DomainError

MOST = 10  # waiting in one chat
GONE = "This message is no longer in the queue. It may already be in progress."
Why = Literal["", "stopped", "failed", "question", "editing", "busy", "restart"]
Key = tuple[str, str]  # user and chat
log = logging.getLogger("assistant")


@dataclass(frozen=True)
class Asker:
    """The user who asks, and how their assistant answers."""

    user_id: str
    runs: RunStorePort
    queue: QueuePort
    # The answer to a question from the queue, and the question that was stopped for it, if any.
    answer: Callable[[Queued, str], AsyncGenerator[AnswerEvent, None]]
    explain: Callable[[Exception], str] = str


class QueueQuestions:
    """Every question of a chat goes through here, so this knows whether one is being answered.

    In the memory of this one process, like the answers themselves. What waits is in the database.
    """

    def __init__(
        self, answers: RunAnswers, live: LivePort, may: Callable[[str], Awaitable[bool]]
    ) -> None:
        self._answers = answers
        self._live = live
        self._may = may  # whether the user may still use the app
        self._locks: dict[str, asyncio.Lock] = {}
        self._busy: dict[Key, str] = {}  # the run of a chat, until it is settled what comes next
        self._hurry: set[Key] = set()  # the user wants the next one now
        self._why: dict[Key, Why] = {}  # why a queue stands still
        self._edited: set[str] = set()  # IDs of those open for editing

    def _alone(self, user_id: str) -> asyncio.Lock:
        """One thing after the other for each user, or two could begin in the same chat."""
        return self._locks.setdefault(user_id, asyncio.Lock())

    async def ask(
        self,
        asker: Asker,
        run: Run,
        mentions: tuple[str, ...],
        events: Callable[[], AsyncGenerator[AnswerEvent, None]],
    ) -> bool:
        """Answers it now, or keeps it for later if the chat is busy. True if it waits."""
        async with self._alone(asker.user_id):
            if self._answers.knows(asker.user_id, run.id):
                return False  # it came twice
            key = asker.user_id, run.conversation_id
            if key not in self._busy or not asker.queue.configured:
                await self._begin(asker, run, events)
                return False
            waiting = await asker.queue.waiting(run.conversation_id)
            if len(waiting) >= MOST and run.id not in {q.id for q in waiting}:
                raise DomainError(f"You can queue up to {MOST} messages per chat.")
            await asker.queue.add(Queued(run.id, run.conversation_id, run.question, mentions))
            return True

    async def waiting(self, asker: Asker, chat: str) -> tuple[list[Queued], Why]:
        """What waits, and why it does not go on. Empty: it does, after the present answer."""
        if not asker.queue.configured:
            return [], ""
        async with self._alone(asker.user_id):  # never between one answer and the next
            found, key = await asker.queue.waiting(chat), (asker.user_id, chat)
            goes_on = key in self._busy or not found
            return found, "" if goes_on else self._why.get(key, "restart")

    async def now(self, asker: Asker, chat: str, queued_id: str) -> None:
        """This one next, instead of what is being answered. The others keep their order."""
        async with self._alone(asker.user_id):
            if not await asker.queue.put_first(chat, queued_id):
                raise DomainError(GONE)
            self._edited.discard(queued_id)
            key = asker.user_id, chat
            if key in self._busy:
                self._hurry.add(key)
                self._answers.stop(asker.user_id, self._busy[key])  # `_after` does the rest
                return
            await self._go_on(asker, chat)

    async def go_on(self, asker: Asker, chat: str) -> None:
        async with self._alone(asker.user_id):
            if (asker.user_id, chat) in self._busy:
                return
            # Whoever presses this is not editing, or the page that did is gone.
            self._edited -= {q.id for q in await asker.queue.waiting(chat)}
            await self._go_on(asker, chat)

    async def edit(self, asker: Asker, chat: str, queued_id: str) -> None:
        """It is not asked while the user changes it."""
        async with self._alone(asker.user_id):
            if queued_id not in {q.id for q in await asker.queue.waiting(chat)}:
                raise DomainError(GONE)
            self._edited.add(queued_id)

    async def edited(self, asker: Asker, chat: str, queued_id: str, new: Queued | None) -> None:
        """The user is done with it, and has left it as it was if there is nothing new."""
        async with self._alone(asker.user_id):
            self._edited.discard(queued_id)
            if new and not await asker.queue.reword(new):
                raise DomainError(GONE)
            await self._was_edited(asker, chat)

    async def remove(self, asker: Asker, chat: str, queued_id: str) -> None:
        async with self._alone(asker.user_id):
            self._edited.discard(queued_id)
            if not await asker.queue.remove(chat, queued_id):
                raise DomainError(GONE)
            await self._was_edited(asker, chat)

    async def chat_deleted(self, user_id: str, chat: str) -> None:
        """What is being answered there would bring it back. What waited went with it."""
        async with self._alone(user_id):
            if run_id := self._busy.get((user_id, chat)):
                self._answers.stop(user_id, run_id)

    async def _was_edited(self, asker: Asker, chat: str) -> None:
        key = asker.user_id, chat
        if key not in self._busy and self._why.get(key) == "editing":
            self._stand_still(key, await self._next(asker, chat))

    async def _go_on(self, asker: Asker, chat: str) -> None:
        """Because the user said so, who is then told why not."""
        why = await self._next(asker, chat)
        self._stand_still((asker.user_id, chat), why)
        if why == "busy":
            raise DomainError(
                f"You can have up to {AT_ONCE} answers in progress. Wait for one to finish."
            )

    async def _begin(self, asker: Asker, run: Run, events) -> None:
        await self._answers.start(
            asker.user_id, run, events, asker.runs, asker.explain, partial(self._after, asker)
        )
        if run.conversation_id:
            key = asker.user_id, run.conversation_id
            self._busy[key] = run.id
            self._why.pop(key, None)

    async def _after(self, asker: Asker, run: Run) -> None:
        if not run.conversation_id:
            return
        key = asker.user_id, run.conversation_id
        async with self._alone(asker.user_id):
            hurry = key in self._hurry
            self._hurry.discard(key)
            self._busy.pop(key, None)
            if not asker.queue.configured:
                return
            if not hurry and run.status != "done":
                why = "stopped" if run.status == "stopped" else "failed"
            elif not hurry and run.answer and run.answer.asks:
                why = "question"
            else:
                stopped = run.question if run.status == "stopped" else ""
                why = await self._next(asker, run.conversation_id, stopped)
            self._stand_still(key, why)

    async def _next(self, asker: Asker, chat: str, stopped: str = "") -> Why:
        """Begins with the first that waits, if there is one. Otherwise why it cannot."""
        try:
            waiting = await asker.queue.waiting(chat)
            if not waiting:
                return ""
            first = waiting[0]
            if first.id in self._edited:
                return "editing"
            if not self._answers.room(asker.user_id):
                return "busy"
            if not await self._may(asker.user_id) or not await asker.queue.take(chat, first.id):
                return "failed"
            run = Run(first.id, chat, first.question, datetime.now(UTC))
            await self._begin(asker, run, lambda: asker.answer(first, stopped))
            return ""
        except DomainError as error:
            log.warning("The next question was not begun: %s", type(error).__name__)
            return "failed"

    def _stand_still(self, key: Key, why: Why) -> None:
        if why:
            self._why[key] = why
            self._live.changed(key[0], "queue")
