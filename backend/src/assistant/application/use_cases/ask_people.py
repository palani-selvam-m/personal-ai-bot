"""Asks other people's bots on behalf of one user, and gathers what they say."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from assistant.application.ports.requests import (
    BotNetwork,
    Member,
    Reply,
    RequestStore,
)
from assistant.application.use_cases.find_people import FindPeople
from assistant.domain.entities.identity import Identity
from assistant.domain.entities.job import Colleague, Job
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import (
    LABELS,
    MAX_PEOPLE,
    OWNER_TIME,
    QUESTION_TIME,
    RequestType,
)


@dataclass(frozen=True)
class PeopleQuestion:
    question: str
    names: list[str] = field(default_factory=list)  # empty: find out who could know


@dataclass(frozen=True)
class Said:
    who: str
    question: str
    text: str


@dataclass(frozen=True)
class Asked:
    said: list[Said] = field(default_factory=list)
    jobs: list[Job] = field(default_factory=list)  # questions the owner decides on, to confirm
    warnings: list[str] = field(default_factory=list)


class AskPeople:
    def __init__(
        self,
        user: Identity,
        find: FindPeople,
        store: RequestStore,
        network: BotNetwork,
        now: Callable[[], datetime],
    ) -> None:
        self._user = user
        self._find = find
        self._store = store
        self._network = network
        self._now = now

    @property
    def available(self) -> bool:
        me = self._user.email
        return bool(me) and self._store.configured and self._find.anyone(me)

    async def __call__(self, questions: list[PeopleQuestion], tell: Callable[[str], None]) -> Asked:
        said: list[Said] = []
        warnings: list[str] = []
        todo: list[tuple[Member, str]] = []
        try:
            async with asyncio.timeout(QUESTION_TIME.total_seconds()):
                tell("Finding the right people")
                for item in questions:
                    found = await self._find(self._user.email, item.question, item.names)
                    warnings += found.warnings
                    if found.problem:
                        said.append(Said("Nobody asked yet", item.question, found.problem))
                    todo += [(member, item.question) for member in found.people]
                if len({m.email for m, _ in todo}) > MAX_PEOPLE:
                    problem = f"I can ask at most {MAX_PEOPLE} people for one message."
                    return Asked([Said("Nobody asked yet", "", problem)], [], warnings)
                if todo:
                    tell(f"Asking {_listed(dict.fromkeys(m.name for m, _ in todo))}")
                replies = await asyncio.gather(*(self._ask(m, q) for m, q in todo))
        except TimeoutError:
            return Asked(said, [], [*warnings, "Asking the others took too long."])
        jobs = []
        for (member, question), reply in zip(todo, replies, strict=True):
            said.append(Said(member.name, question, _spoken(member, reply)))
            warnings += [f"{member.name}: {w}" for w in reply.warnings]
            if reply.can_ask:
                jobs.append(self._card(member, question, reply.can_ask))
        return Asked(said, jobs, warnings)

    async def _ask(self, member: Member, question: str) -> Reply:
        try:
            profile = (await self._store.profiles([member.email])).get(member.email)
            if profile is None:
                return Reply("failed", f"{member.name} does not use the assistant yet.")
            return await self._network.ask(self._user.id, profile.bot_id, question)
        except DomainError as error:
            return Reply("failed", warnings=[str(error)])

    def _card(self, member: Member, question: str, topics: list[RequestType]) -> Job:
        return Job(
            title=f"Ask {member.name}",
            details=Colleague(
                person=member.name,
                email=member.email,
                question=question,
                topics=[t.value for t in topics],
                deadline=self._now() + OWNER_TIME,
            ),
        )

    # For the questions their owner decides on, once the user has confirmed

    async def ask_owner(self, job: Job) -> Reply:
        asked: Colleague = job.details
        topics = [RequestType(t) for t in asked.topics]
        return await self._network.ask_owner(
            self._user.id, await self._bot(asked), asked.question, topics, job.id
        )

    async def withdraw(self, job: Job) -> None:
        await self._network.withdraw(self._user.id, await self._bot(job.details), job.id)

    async def _bot(self, asked: Colleague) -> str:
        profile = (await self._store.profiles([asked.email])).get(asked.email)
        if profile is None:
            raise DomainError(f"{asked.person} does not use the assistant yet.")
        return profile.bot_id


def _spoken(member: Member, reply: Reply) -> str:
    parts = []
    if reply.text and reply.state == "answered":
        parts.append(
            f"{reply.text}\n\n(Answered by {member.name}'s assistant, from {_names(reply.topics)}.)"
        )
    elif reply.text:
        parts.append(f"No answer about {member.name}. {reply.text}")
    elif reply.state == "failed":
        parts.append(f"{member.name}'s assistant gave no answer.")
    if reply.can_ask:
        parts.append(
            f"{member.name} decides on {_names(reply.can_ask)}. Nothing was asked there yet: that "
            f"needs the button on the card “Ask {member.name}” below."
        )
    return "\n\n".join(parts) or f"{member.name}'s assistant has nothing it could look at."


def _names(topics: list[RequestType]) -> str:
    return _listed(LABELS[t] for t in topics)


def _listed(names) -> str:
    *first, last = names
    return f"{', '.join(first)} and {last}" if first else last
