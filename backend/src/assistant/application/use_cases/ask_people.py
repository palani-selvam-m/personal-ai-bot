"""Asks other people's bots on behalf of one user, and gathers what they say."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from assistant.application.patience import patient
from assistant.application.ports.requests import (
    BotNetwork,
    Reply,
    RequestStore,
)
from assistant.application.use_cases.find_people import FindPeople, Team
from assistant.application.use_cases.run_chain import RunChain, Standing
from assistant.domain.entities.identity import Identity
from assistant.domain.entities.job import Chain, Colleague, Job, Notice, Recipient, Target
from assistant.domain.errors import DomainError, NotAllowed
from assistant.domain.policies.access import (
    LABELS,
    MAX_AT_ONCE,
    MAX_PEOPLE,
    MAX_WORKING,
    MOST_TIME,
    QUESTION_TIME,
    RequestType,
    for_each,
    worded,
)
from assistant.domain.policies.jobs import wait
from assistant.domain.policies.team_chart import Place

NOBODY = "Nobody asked yet"
NOT_HERE = "not on Autobot yet"
NOT_BELOW = "not below you on the Team Chart"
OWN = "the user themselves"


@dataclass(frozen=True)
class PeopleQuestion:
    question: str
    names: list[str] = field(default_factory=list)  # empty: find out who could know
    wanted: str = ""  # the question with what is answered marked. Empty: all is open
    ids: tuple[str, ...] = ()  # people the user picked with @
    team: bool = False  # also everyone below them, or below the user if nobody is named
    until: datetime | None = None  # by when they are to answer, if the user said so

    @property
    def text(self) -> str:
        return worded(self.question, self.wanted)


@dataclass(frozen=True)
class Contact:
    """Someone who is to be told something. Known by one of the IDs, or else only by name."""

    name: str
    employee_id: str = ""
    user_id: str = ""
    about: list[str] = field(default_factory=list)  # their own records, for them to read


@dataclass(frozen=True)
class Prepared:
    text: str  # who is on the card, who is not, and why
    job: Job | None = None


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

    async def leads(self) -> list[str]:
        """Who below the user has a team. A model has to know that to tell who is meant."""
        try:
            return [p.name for p in await self._find.leads(self._user.id)]
        except DomainError:
            return []

    async def __call__(self, questions: list[PeopleQuestion], tell: Callable[[str], None]) -> Asked:
        said: list[Said] = []
        warnings: list[str] = []
        todo: list[tuple[Place, PeopleQuestion]] = []
        further: list[Job] = []  # nothing goes to them before the user has chosen the way
        try:
            async with patient(QUESTION_TIME, MOST_TIME):
                tell("Finding the right people")
                asking = []
                for item in questions:
                    if item.team:
                        team = await self._find.team(self._user.id, item.names, item.ids)
                        if team.problem or team.leads:
                            text, reached = team.problem, []
                            if not text:
                                further.append(self._team(item, team))
                                text = _gathered(team, further[-1])
                            said.append(Said(NOBODY, item.text, text, False))
                            continue
                        # Nobody has a team, so these few are asked like anyone else.
                        ids = tuple(p.user_id for p in team.people)
                        text = for_each(item.question) if len(ids) > 1 else item.question
                        item = replace(item, question=text, names=[], ids=ids)
                    asking.append(item)
                for item in asking:
                    found = await self._find(self._user.id, item.question, item.names, item.ids)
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
                    problem = f"You can ask up to {MAX_PEOPLE} people at once."
                    return Asked([Said(NOBODY, "", problem, False)], [], warnings)
                if len(asked) > MAX_AT_ONCE:  # each costs an answer, so this needs a click
                    for item in asking:
                        targets = [Target(m.name, m.user_id, []) for m, q in todo if q is item]
                        if not targets:
                            continue
                        further.append(self._way(item, targets))
                        names = _listed(t.person for t in targets)
                        text = (
                            f"Not sent yet. This will go to several people: {names}. "
                            "Approve it on the card."
                        )
                        said.append(Said(NOBODY, item.text, text, False))
                    todo = []
                if todo:
                    tell(f"Asking {_listed(dict.fromkeys(m.name for m, _ in todo))}")
                replies = await asyncio.gather(*(self._ask(m, q) for m, q in todo))
        except TimeoutError:
            return Asked(said, [], [*warnings, "The request to your colleagues timed out."])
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
                return Reply("failed", f"{member.name} isn't using Autobot yet."), False
            reply = await self._network.ask(
                self._user.id, profile.bot_id, item.question, wanted=item.wanted
            )
            return reply, True
        except DomainError as error:
            return Reply("failed", warnings=[str(error)]), False

    def _card(self, member: Place, item: PeopleQuestion, reply: Reply) -> Job:
        deadline, hours = wait(item.until, self._now())
        return Job(
            title=f"Ask {member.name}",
            details=Colleague(
                person=member.name,
                user_id=member.user_id,
                question=item.question,
                topics=[t.value for t in reply.can_ask],
                deadline=deadline,
                hours=hours,
                # What was answered already is marked, so that the owner only has the rest.
                wanted=reply.rest if reply.text else item.wanted,
            ),
        )

    def _way(self, item: PeopleQuestion, targets: list[Target]) -> Job:
        deadline, hours = wait(item.until, self._now())
        return Job(
            title=f"Ask about {_listed(t.person for t in targets)}",
            details=Chain(item.question, targets, deadline, wanted=item.wanted, hours=hours),
        )

    def _team(self, item: PeopleQuestion, team: Team) -> Job:
        """One card for all of it: each lead's bot asks everyone below and reports once."""
        many = f"({len(team.people)} people)"
        if not item.names and not item.ids:
            count = len(team.leads)
            title = f"Ask your {count} teams {many}" if count > 1 else f"Ask your team {many}"
        elif len(team.heads) == 1:
            title = f"Ask {team.heads[0].name} and their team {many}"
        else:
            title = f"Ask {_listed(h.name for h in team.heads)} with their teams {many}"
        people = [Target(p.name, p.user_id, team.through[p.user_id]) for p in team.people]
        deadline, hours = wait(item.until, self._now())
        way = Chain(item.question, people, deadline, wanted=item.wanted, team=True, hours=hours)
        return Job(title=title, details=way)

    # For messages that people confirm, without any AI on their side

    async def mentioned(self, ids: Sequence[str]) -> list[Place]:
        """Those of them the user may have asked. A page can send any ID."""
        below = await self._find.below(self._user.id)
        return [below[i] for i in ids if i in below]

    async def prepare(
        self, message: str, contacts: list[Contact], until: datetime | None = None
    ) -> Prepared:
        """A card with everyone who can be told. Nothing goes out before the user's click.
        `until`: by when they are to confirm it, if the user said so."""
        below = await self._find.below(self._user.id)
        known = await self._find.employees() if any(c.employee_id for c in contacts) else {}
        ids = {}
        for contact in contacts:
            user_id = contact.user_id or known.get(contact.employee_id, "")
            if not user_id and not contact.employee_id:
                found = await self._find(self._user.id, message, [contact.name])
                if found.problem:
                    return Prepared(f"Nothing was prepared. {found.problem}")
                user_id = found.people[0].user_id
            ids[id(contact)] = user_id
        bots = await self._store.profiles([i for i in ids.values() if i in below])
        people: dict[str, Recipient] = {}
        others: list[Recipient] = []
        own: list[Contact] = []
        for contact in contacts:
            user_id = ids[id(contact)]
            if user_id == self._user.id or (
                contact.employee_id and contact.employee_id == self._user.employee_id
            ):
                own.append(contact)
            elif user_id in bots:
                through = [p.name for p in await self._find.between(self._user.id, user_id)]
                name = below[user_id].name
                people[user_id] = Recipient(name, user_id, through, contact.about)
            else:
                here = user_id and user_id not in below
                why = NOT_BELOW if here else NOT_HERE
                name = below[user_id].name if user_id in below else contact.name
                others.append(Recipient(name, about=contact.about, why_not=why))
        listed = list(people.values())
        if len(listed) > MAX_PEOPLE:
            raise DomainError(f"You can select up to {MAX_PEOPLE} people.")
        lines = [f"- {p.person}: on the card, nothing sent yet{_about(p.about)}" for p in listed]
        lines += [f"- {p.person}: cannot be told, {p.why_not}{_about(p.about)}" for p in others]
        lines += [f"- {c.name}: {OWN}, so not on the card{_about(c.about)}" for c in own]
        if not listed:
            return Prepared("\n".join(["Nobody can be told, so there is no card.", *lines]))
        head = "Nothing was sent. A card below waits for the user to check it and press the button."
        return Prepared("\n".join([head, *lines]), self._notice(message, listed, others, until))

    def _notice(
        self,
        message: str,
        people: list[Recipient],
        others: list[Recipient],
        until: datetime | None,
    ) -> Job:
        who = _listed(p.person for p in people) if len(people) < 4 else f"{len(people)} people"
        deadline, hours = wait(until, self._now())
        details = Notice(message, people, deadline, others, hours=hours)
        return Job(title=f"Tell {who}", details=details)

    async def notify(self, job: Job) -> list[Standing]:
        """Puts it before each of them the first time, and then says how it stands."""
        notice: Notice = job.details
        places = asyncio.Semaphore(MAX_WORKING)

        async def look(person: Recipient) -> Standing:
            async with places:
                try:
                    return await self._chain.look(
                        self._user.id, notice.key(job.id, person), notice.text_for(person),
                        [person.user_id], notice.direct and bool(person.through),
                        notice.deadline, notice=True,
                    )  # fmt: skip
                except NotAllowed as error:  # the others are told all the same
                    return Standing(True, f"{person.person}: {error}")

        return await asyncio.gather(*(look(person) for person in notice.people))

    # For questions to people further down, once the user has chosen the way

    async def pass_on(self, job: Job) -> Standing:
        way: Chain = job.details
        people = [t.user_id for t in way.people]
        return await self._chain.look(
            self._user.id, job.id, way.question, people, way.direct, way.deadline, way.wanted,
            team=way.team,
        )  # fmt: skip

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
            until=asked.deadline,
        )

    async def withdraw(self, job: Job) -> None:
        if isinstance(job.details, Notice):
            for person in job.details.people:
                await self._chain.withdraw(self._user.id, job.details.key(job.id, person))
            return
        if isinstance(job.details, Chain):
            await self._chain.withdraw(self._user.id, job.id)
            return
        await self._network.withdraw(self._user.id, await self._bot(job.details), job.id)

    async def _bot(self, asked: Colleague) -> str:
        profile = (await self._store.profiles([asked.user_id])).get(asked.user_id)
        if profile is None:
            raise DomainError(f"{asked.person} isn't using Autobot yet.")
        return profile.bot_id


def _spoken(member: Place, reply: Reply) -> str:
    parts = []
    if reply.text and reply.state == "answered":
        source = f", from {_names(reply.topics)}" if reply.topics else ""
        parts.append(f"{reply.text}\n\n(Answered by {member.name}'s assistant{source}.)")
    elif reply.text:
        parts.append(f"No answer about {member.name}. {reply.text}")
    elif reply.state == "failed":
        parts.append(f"No response from {member.name}'s assistant.")
    if reply.can_ask and reply.text:
        parts.append(
            f"Still waiting for {member.name}:\n{_open(reply)}\n\nThey were not asked yet: that "
            f"needs the button on the card “Ask {member.name}” below."
        )
    elif reply.can_ask:
        parts.append(
            f"Their assistant could not answer this for certain:\n{_open(reply)}\n\nSo nothing was "
            f"shared yet, and {member.name} was not asked: that needs the button on the card "
            f"“Ask {member.name}” below."
        )
    return "\n\n".join(parts) or f"{member.name}'s assistant has no connected apps to search."


def _open(reply: Reply) -> str:
    return "\n".join(f"- {part}" for part in reply.open)


def _choose(target: Target) -> str:
    return (
        f"Nothing was asked yet. {target.person} works for {_listed(target.through)}. Choose on "
        "the card below whether to ask through them or directly."
    )


def _gathered(team: Team, job: Job) -> str:
    leads = _listed(p.name for p in team.leads)
    return (
        f"Nothing was asked yet. The card below, “{job.title}”, asks each of these for their own "
        f"part: {_listed(p.name for p in team.people)}. There is then one report per team, put "
        f"together by the assistant of its lead ({leads}). It needs the button on the card."
    )


def _about(records: list[str]) -> str:
    return f". About: {'; '.join(records)}" if records else ""


def _names(topics: list[RequestType]) -> str:
    return _listed(LABELS[t] for t in topics)


def _listed(names) -> str:
    *first, last = names
    return f"{', '.join(first)} and {last}" if first else last
