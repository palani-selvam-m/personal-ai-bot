"""Asks other people's bots on behalf of one user, and gathers what they say."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from assistant.application.ports.requests import (
    BotNetwork,
    Reply,
    RequestStore,
)
from assistant.application.use_cases.find_people import FindPeople
from assistant.application.use_cases.run_chain import RunChain, Standing
from assistant.domain.entities.identity import Identity
from assistant.domain.entities.job import Chain, Colleague, Job, Target
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import (
    LABELS,
    MAX_PEOPLE,
    OWNER_TIME,
    QUESTION_TIME,
    RequestType,
    worded,
)
from assistant.domain.policies.team_chart import Place

NOBODY = "Nobody asked yet"


@dataclass(frozen=True)
class PeopleQuestion:
    question: str
    names: list[str] = field(default_factory=list)  # empty: find out who could know
    wanted: str = ""  # only these parts of it, one on each line. Empty: all of it

    @property
    def text(self) -> str:
        return worded(self.question, self.wanted)


@dataclass(frozen=True)
class Said:
    who: str
    question: str
    text: str
    reached: bool = True  # whether their assistant got the question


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
        chain: RunChain | None = None,
    ) -> None:
        self._chain = chain
        self._user = user
        self._find = find
        self._store = store
        self._network = network
        self._now = now

    async def available(self) -> bool:
        try:
            return self._store.configured and await self._find.anyone(self._user.id)
        except DomainError:  # if the chart cannot be read, nobody is asked
            return False

    async def __call__(self, questions: list[PeopleQuestion], tell: Callable[[str], None]) -> Asked:
        said: list[Said] = []
        warnings: list[str] = []
        todo: list[tuple[Place, PeopleQuestion]] = []
        further: list[Job] = []  # nothing goes to them before the user has chosen the way
        try:
            async with asyncio.timeout(QUESTION_TIME.total_seconds()):
                tell("Finding the right people")
                for item in questions:
                    found = await self._find(self._user.id, item.question, item.names)
                    warnings += found.warnings
                    if found.problem:
                        said.append(Said(NOBODY, item.text, found.problem, False))
                    targets = []
                    for member in found.people:
                        between = await self._find.between(self._user.id, member.user_id)
                        if between:
                            through = [p.name for p in between]
                            targets.append(Target(member.name, member.user_id, through))
                        else:
                            todo.append((member, item))
                    if targets:
                        further.append(self._way(item, targets))
                        said += [Said(t.person, item.text, _choose(t), False) for t in targets]
                asked = {m.user_id for m, _ in todo} | {
                    t.user_id for job in further for t in job.details.people
                }
                if len(asked) > MAX_PEOPLE:
                    problem = f"I can ask at most {MAX_PEOPLE} people for one message."
                    return Asked([Said(NOBODY, "", problem, False)], [], warnings)
                if todo:
                    tell(f"Asking {_listed(dict.fromkeys(m.name for m, _ in todo))}")
                replies = await asyncio.gather(*(self._ask(m, q) for m, q in todo))
        except TimeoutError:
            return Asked(said, [], [*warnings, "Asking the others took too long."])
        jobs = further
        for (member, question), (reply, reached) in zip(todo, replies, strict=True):
            said.append(Said(member.name, question.text, _spoken(member, reply), reached))
            warnings += [f"{member.name}: {w}" for w in reply.warnings]
            if reply.can_ask:
                jobs.append(self._card(member, question, reply))
        return Asked(said, jobs, warnings)

    async def _ask(self, member: Place, item: PeopleQuestion) -> tuple[Reply, bool]:
        """The reply, and whether the question reached their assistant."""
        try:
            profile = (await self._store.profiles([member.user_id])).get(member.user_id)
            if profile is None:
                return Reply("failed", f"{member.name} does not use the assistant yet."), False
            reply = await self._network.ask(
                self._user.id, profile.bot_id, item.question, wanted=item.wanted
            )
            return reply, True
        except DomainError as error:
            return Reply("failed", warnings=[str(error)]), False

    def _card(self, member: Place, item: PeopleQuestion, reply: Reply) -> Job:
        return Job(
            title=f"Ask {member.name}",
            details=Colleague(
                person=member.name,
                user_id=member.user_id,
                question=item.question,
                topics=[t.value for t in reply.can_ask],
                deadline=self._now() + OWNER_TIME,
                wanted=item.wanted,
            ),
        )

    def _way(self, item: PeopleQuestion, targets: list[Target]) -> Job:
        return Job(
            title=f"Ask about {_listed(t.person for t in targets)}",
            details=Chain(
                item.question, targets, self._now() + OWNER_TIME, wanted=item.wanted
            ),
        )

    # For questions to people further down, once the user has chosen the way

    async def pass_on(self, job: Job) -> Standing:
        way: Chain = job.details
        people = [t.user_id for t in way.people]
        return await self._chain.look(
            self._user.id, job.id, way.question, people, way.direct, way.deadline, way.wanted
        )

    # For the questions their owner decides on, once the user has confirmed

    async def ask_owner(self, job: Job) -> Reply:
        asked: Colleague = job.details
        topics = [RequestType(t) for t in asked.topics]
        return await self._network.ask_owner(
            self._user.id,
            await self._bot(asked),
            asked.question,
            topics,
            job.id,
            wanted=asked.wanted,
        )

    async def withdraw(self, job: Job) -> None:
        if isinstance(job.details, Chain):
            await self._chain.withdraw(self._user.id, job.id)
            return
        await self._network.withdraw(self._user.id, await self._bot(job.details), job.id)

    async def _bot(self, asked: Colleague) -> str:
        profile = (await self._store.profiles([asked.user_id])).get(asked.user_id)
        if profile is None:
            raise DomainError(f"{asked.person} does not use the assistant yet.")
        return profile.bot_id


def _spoken(member: Place, reply: Reply) -> str:
    parts = []
    if reply.text and reply.state == "answered":
        source = f", from {_names(reply.topics)}" if reply.topics else ""
        parts.append(f"{reply.text}\n\n(Answered by {member.name}'s assistant{source}.)")
    elif reply.text:
        parts.append(f"No answer about {member.name}. {reply.text}")
    elif reply.state == "failed":
        parts.append(f"{member.name}'s assistant gave no answer.")
    if reply.can_ask:
        parts.append(
            f"Their assistant could not answer this for certain:\n{_open(reply)}\n\nSo nothing was "
            f"shared yet, and {member.name} was not asked: that needs the button on the card "
            f"“Ask {member.name}” below."
        )
    return "\n\n".join(parts) or f"{member.name}'s assistant has nothing it could look at."


def _open(reply: Reply) -> str:
    return "\n".join(f"- {part}" for part in reply.open)


def _choose(target: Target) -> str:
    return (
        f"Nothing was asked yet. {target.person} works for {_listed(target.through)}. Choose on "
        "the card below whether to ask through them or directly."
    )


def _names(topics: list[RequestType]) -> str:
    return _listed(LABELS[t] for t in topics)


def _listed(names) -> str:
    *first, last = names
    return f"{', '.join(first)} and {last}" if first else last
