import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import replace

from assistant.application import tracing
from assistant.application.ports.actions import ActionStorePort
from assistant.application.ports.agent import AgentPort
from assistant.application.ports.changes import ChangeStorePort
from assistant.application.ports.conversations import ConversationPort
from assistant.application.ports.jobs import JobStorePort
from assistant.application.use_cases.keep_notes import KeepNotes
from assistant.domain.entities.answer import Answer, AnswerEvent, Message
from assistant.domain.entities.conversation import SavedMessage
from assistant.domain.entities.note import Note
from assistant.domain.errors import DomainError
from assistant.domain.policies.history import within

log = logging.getLogger("assistant")
CHAT_TOKENS = 12_000  # of a chat that go along with a question
STOPPED = (
    "(The user stopped this before it was answered. Some of it may have been done already, so look "
    "before you repeat a change.)"
)


class AskAgent:
    def __init__(
        self,
        agent: AgentPort,
        conversations: ConversationPort | None = None,
        actions: ActionStorePort | None = None,
        jobs: JobStorePort | None = None,
        tracer: tracing.Tracer | None = None,
        changes: ChangeStorePort | None = None,
        notes: KeepNotes | None = None,
        limit: int = CHAT_TOKENS,
    ) -> None:
        self._agent = agent
        self._conversations = conversations
        self._actions = actions
        self._jobs = jobs
        self._changes = changes
        self._notes = notes
        self._limit = limit
        self._tracer = tracer or tracing.Tracer()

    async def __call__(
        self,
        question: str,
        history: list[Message],
        conversation_id: str | None = None,
        can_teach: bool = False,
        can_act: bool = False,
        can_follow_up: bool = False,
        can_ask_people: bool = False,
        mentions: Sequence[str] = (),
    ) -> Answer:
        question = self._checked(question)
        can_act = can_act and self._can_keep_actions
        can_follow_up = can_follow_up and bool(self._jobs and self._jobs.configured)
        with self._tracer.trace("question", "chat", conversation_id=conversation_id or ""):
            history, notes = await self._before(conversation_id, question, history)
            answer = await self._agent.ask(
                question, history, can_teach, can_act, can_follow_up, can_ask_people, mentions,
                notes,
            )  # fmt: skip
            return await self._saved(conversation_id, question, answer, history)

    async def stream(
        self,
        question: str,
        history: list[Message],
        conversation_id: str | None = None,
        can_teach: bool = False,
        can_act: bool = False,
        can_follow_up: bool = False,
        can_ask_people: bool = False,
        mentions: Sequence[str] = (),
        stopped: str = "",
    ) -> AsyncGenerator[AnswerEvent, None]:
        """`stopped` is the question the user stopped for this one. It is not saved with the chat,
        but this one may lean on it: "only for this week"."""
        question = self._checked(question)
        can_act = can_act and self._can_keep_actions
        can_follow_up = can_follow_up and bool(self._jobs and self._jobs.configured)

        async def saving() -> AsyncGenerator[AnswerEvent, None]:
            before, notes = await self._before(conversation_id, question, history)
            cut = [Message("user", stopped), Message("assistant", STOPPED)] if stopped else []
            events = self._agent.stream(
                question, [*before, *cut], can_teach, can_act, can_follow_up, can_ask_people,
                mentions, notes,
            )  # fmt: skip
            async with aclosing(events):
                async for event in events:
                    if isinstance(event, Answer):
                        event = await self._saved(conversation_id, question, event, before)
                    yield event

        running = self._tracer.begin("question", "chat", conversation_id=conversation_id or "")
        async with aclosing(tracing.following(running, saving())) as followed:
            async for event in followed:
                yield event

    @property
    def _can_keep_actions(self) -> bool:
        """Only a kept suggestion can be confirmed: it is what guards against doing it twice."""
        return bool(self._actions and self._actions.configured)

    @staticmethod
    def _checked(question: str) -> str:
        question = question.strip()
        if not question:
            raise DomainError("The question is empty.")
        return question

    async def _before(
        self, conversation_id: str | None, question: str, history: list[Message]
    ) -> tuple[list[Message], list[Note]]:
        """What was said before, as much of it as fits, and notes about the rest and other chats.

        The page can show less than was saved, for example if the chat went on elsewhere. If the
        saved chat holds less, an answer could not be saved, and the page knows more.
        """
        notes: list[Note] = []
        if conversation_id and self._conversations and self._conversations.configured:
            try:
                saved = await self._conversations.said(conversation_id)
                history = saved if len(saved) >= len(history) else history
                if self._notes:
                    notes = await self._notes.for_question(question, conversation_id)
            except DomainError as error:  # it is answered all the same
                log.warning("What was said before was not read: %s", tracing.kind_of(error))
        return within(history, self._limit), notes

    async def _saved(
        self, conversation_id: str | None, question: str, answer: Answer, before: list[Message]
    ) -> Answer:
        """Keeps the finished answer. The user still gets it if that fails, with a warning."""
        with tracing.step("stage", "save"):
            return await self._save(conversation_id, question, answer, before)

    async def _save(
        self, conversation_id: str | None, question: str, answer: Answer, before: list[Message]
    ) -> Answer:
        answer = replace(answer, trace=tracing.current())
        if answer.actions:
            try:
                answer = replace(answer, actions=await self._actions.add(answer.actions))
            except DomainError as error:
                problem = f"There is no card to confirm, so ask again later. {error}"
                answer = replace(answer, actions=[], warnings=[*answer.warnings, problem])
        if answer.changes:
            try:
                answer = replace(answer, changes=await self._changes.add(answer.changes))
            except DomainError as error:
                problem = f"Nothing was changed: there is no card to click, so ask again. {error}"
                answer = replace(answer, changes=[], warnings=[*answer.warnings, problem])
        if answer.jobs:
            try:
                answer = replace(answer, jobs=await self._jobs.add(answer.jobs, conversation_id))
            except DomainError as error:
                problem = f"The follow-up could not be prepared, so ask again later. {error}"
                answer = replace(answer, jobs=[], warnings=[*answer.warnings, problem])
        if not conversation_id or not self._conversations or not self._conversations.configured:
            return answer
        asked = SavedMessage("user", question)
        reply = SavedMessage(
            "assistant",
            answer.text,
            answer.tools_used,
            answer.warnings,
            [action.id for action in answer.actions],
            [job.id for job in answer.jobs],
            answer.sources,
            [change.id for change in answer.changes],
            answer.trace,
        )
        try:
            await self._conversations.append(conversation_id, [asked, reply])
        except DomainError as error:
            problem = f"This chat couldn't be saved. {error}"
            return replace(answer, warnings=[*answer.warnings, problem])
        if self._notes:
            said = [*(m.content for m in before), question, answer.text]
            self._notes.after_answer(conversation_id, said, began=not before)
        return answer
