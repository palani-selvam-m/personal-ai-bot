from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import replace

from assistant.application import tracing
from assistant.application.ports.actions import ActionStorePort
from assistant.application.ports.agent import AgentPort
from assistant.application.ports.changes import ChangeStorePort
from assistant.application.ports.conversations import ConversationPort
from assistant.application.ports.jobs import JobStorePort
from assistant.domain.entities.answer import Answer, AnswerEvent, Message
from assistant.domain.entities.conversation import SavedMessage
from assistant.domain.errors import DomainError

MAX_HISTORY = 10


class AskAgent:
    def __init__(
        self,
        agent: AgentPort,
        conversations: ConversationPort | None = None,
        actions: ActionStorePort | None = None,
        jobs: JobStorePort | None = None,
        tracer: tracing.Tracer | None = None,
        changes: ChangeStorePort | None = None,
    ) -> None:
        self._agent = agent
        self._conversations = conversations
        self._actions = actions
        self._jobs = jobs
        self._changes = changes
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
        question, history = self._checked(question, history)
        can_act = can_act and self._can_keep_actions
        can_follow_up = can_follow_up and bool(self._jobs and self._jobs.configured)
        with self._tracer.trace("question", "chat", conversation_id=conversation_id or ""):
            answer = await self._agent.ask(
                question, history, can_teach, can_act, can_follow_up, can_ask_people, mentions
            )
            return await self._saved(conversation_id, question, answer)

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
    ) -> AsyncGenerator[AnswerEvent, None]:
        question, history = self._checked(question, history)
        can_act = can_act and self._can_keep_actions
        can_follow_up = can_follow_up and bool(self._jobs and self._jobs.configured)
        events = self._agent.stream(
            question, history, can_teach, can_act, can_follow_up, can_ask_people, mentions
        )

        async def saving() -> AsyncGenerator[AnswerEvent, None]:
            async with aclosing(events):
                async for event in events:
                    if isinstance(event, Answer):
                        event = await self._saved(conversation_id, question, event)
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
    def _checked(question: str, history: list[Message]) -> tuple[str, list[Message]]:
        question = question.strip()
        if not question:
            raise DomainError("The question is empty.")
        return question, history[-MAX_HISTORY:]

    async def _saved(self, conversation_id: str | None, question: str, answer: Answer) -> Answer:
        """Keeps the finished answer. The user still gets it if that fails, with a warning."""
        with tracing.step("stage", "save"):
            return await self._save(conversation_id, question, answer)

    async def _save(self, conversation_id: str | None, question: str, answer: Answer) -> Answer:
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
        )
        try:
            await self._conversations.append(conversation_id, [asked, reply])
        except DomainError as error:
            return replace(answer, warnings=[*answer.warnings, f"This chat was not saved. {error}"])
        return answer
