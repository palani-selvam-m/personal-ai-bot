from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

from assistant.domain.entities.leg import Leg
from assistant.domain.entities.timeline import Found, Step
from assistant.domain.policies.access import RequestType, Sharing
from assistant.domain.policies.team_chart import Chart

Status = Literal[
    "drafting", "pending", "answered", "rejected", "withdrawn", "expired"
]  # of a question that waits for its owner
ReplyState = Literal["answered", "waiting", "refused", "failed"]


@dataclass(frozen=True)
class Member:
    email: str
    name: str


@dataclass(frozen=True)
class Profile:
    """One person's bot, and what they work on. Never live status, which would soon be wrong."""

    bot_id: str
    owner: str
    name: str = ""
    role: str = ""
    projects: list[str] = field(default_factory=list)
    updated_at: datetime | None = None


@dataclass(frozen=True)
class Line:
    """Said between an owner and their own assistant about a question. It never leaves them."""

    by: Literal["assistant", "owner"]
    text: str


@dataclass(frozen=True)
class BotRequest:
    """A question that its owner decides on. The texts are deleted once they are not needed."""

    id: str
    requester: str
    owner: str
    topics: list[RequestType]
    question: str
    status: Status
    draft: str = ""
    note: str = ""  # where the draft comes from, or why there is none
    answer: str = ""
    created_at: datetime | None = None
    expires_at: datetime | None = None
    trace: str = ""  # of the question of the asker that it began with
    leg: str = ""  # the step it belongs to, when it was passed on
    origin: str = ""  # who began it, when `requester` only passed it on
    wanted: str = ""  # the question with what is answered marked. Empty: all of it is open
    talk: list[Line] = field(default_factory=list)
    notice: bool = False  # a message to confirm or reply to. No assistant works on it


@dataclass(frozen=True)
class Exchange:
    """One question about someone and what was said, for that person to read."""

    id: str
    requester: str
    question: str
    answer: str = ""  # exactly what was sent, or nothing
    note: str = ""
    at: datetime | None = None
    origin: str = ""  # who began it, when `requester` only passed it on
    steps: list[Step] = field(default_factory=list)


@dataclass(frozen=True)
class BotAnswer:
    text: str
    warnings: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)  # sources that could not be read
    looked: list[str] = field(default_factory=list)  # sources it tried, also those that failed
    # What it was made from, only for the check of the answer: it can hold more than was asked.
    evidence: str = field(default="", repr=False)
    unproven: bool = False  # it says something that no record supports


@dataclass(frozen=True)
class Checked:
    """What an answer is worth. "I cannot see it" holds no fact, so it answers nothing."""

    open: list[str]  # parts of the question without an answer, each clear on its own
    facts: bool = True
    unsure: list[str] = field(default_factory=list)  # answered, but not reliably
    closed: list[str] = field(default_factory=list)  # only what is not shared could tell
    answered: list[str] = field(default_factory=list)  # for certain, in the question's own words


@dataclass(frozen=True)
class Told:
    """What an assistant makes of its owner's words."""

    say: str  # to the owner
    draft: str  # what would be sent, once the owner presses Send
    failed: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Reply:
    """What one bot tells another."""

    state: ReplyState
    text: str = ""
    topics: list[RequestType] = field(default_factory=list)  # where the answer comes from
    can_ask: list[RequestType] = field(default_factory=list)  # the owner decides on these
    warnings: list[str] = field(default_factory=list)
    request_id: str = ""
    open: list[str] = field(default_factory=list)  # parts that this does not answer
    rest: str = ""  # the question with what this answers marked. Empty: nothing of it is
    looked: list[RequestType] = field(default_factory=list)  # where the bot really looked
    found: Found = ""  # what it found there, also when the owner has to check it first


class OrgDirectory(Protocol):
    async def chart(self) -> Chart:
        """As it is now. Read it again for every question."""

    async def employees(self) -> dict[str, str]:
        """The identity behind each Employee ID, of those who have signed in here."""


class RequestStore(Protocol):
    """People are given and returned by the ID of their identity."""

    @property
    def configured(self) -> bool: ...

    async def save_profile(
        self, owner: str, name: str, role: str, projects: list[str] | None
    ) -> Profile:
        """Makes the person's bot known. None leaves the projects as they are."""

    async def profile(self, owner: str) -> Profile | None: ...

    async def people(self, owners: Iterable[str]) -> dict[str, Member]:
        """What the ERP calls them, and their address there."""

    async def profiles(self, owners: Iterable[str]) -> dict[str, Profile]:
        """Only of people who can use the app now."""

    async def profile_of(self, bot_id: str) -> Profile | None: ...

    async def sharing(self, owner: str) -> dict[RequestType, Sharing]: ...

    async def save_sharing(self, owner: str, request: RequestType, choice: Sharing) -> None: ...

    async def create(
        self,
        request_id: str,
        requester: str,
        owner: str,
        topics: list[RequestType],
        question: str,
        leg: Leg | None = None,
        origin: str = "",
        wanted: str = "",
        draft: str = "",
        until: datetime | None = None,
    ) -> tuple[BotRequest, bool]:
        """An ID that exists already gives that request again, and False. One that belongs to a
        step waits as long as the whole question does, any other until `until`. `draft`: what was
        found already."""

    async def get(self, request_id: str) -> BotRequest | None: ...

    async def extend(self, requester: str, request_id: str, until: datetime) -> None:
        """The asker gives its owner more or less time. Does nothing if it is not waiting, or if
        that is its end already."""

    async def waiting(self, owner: str) -> list[BotRequest]: ...

    async def drafting(self) -> list[BotRequest]:
        """Everyone's, for after a restart."""

    async def save_draft(self, request_id: str, draft: str, note: str, say: str = "") -> bool:
        """`say`: what the assistant tells the owner, added to their conversation."""

    async def tell(
        self, owner: str, request_id: str, talk: list[Line], draft: str
    ) -> BotRequest | None:
        """The owner has said something, and the assistant works on it. None unless it waits for
        this owner, not yet drafting."""

    async def redraft(self, owner: str, request_id: str) -> BotRequest | None:
        """Has a new draft made. None unless it waits for this owner, not yet drafting. The old one
        stays until then."""

    async def decide(self, owner: str, request_id: str, status: Status, answer: str) -> bool:
        """True once, and only for the owner of a request that still waits."""

    async def withdraw(self, requester: str, request_id: str) -> None:
        """The asker needs it no more: it stops waiting, and its texts go."""

    async def save_exchange(self, owner: str, exchange: Exchange) -> None:
        """An ID that exists already gets the new answer, note and steps."""

    async def save_steps(self, owner: str, exchange_ids: list[str], steps: list[Step]) -> None:
        """Only for exchanges that are there."""

    async def exchange(self, owner: str, exchange_id: str) -> Exchange | None:
        """None if it is not about this person, or no longer kept."""

    async def record(
        self,
        requester: str,
        owner: str,
        request: str,
        outcome: str,
        exchange: str,
        origin: str = "",
    ) -> None: ...

    async def log_about(self, owner: str) -> list[dict]: ...


class Responder(Protocol):
    """The bots themselves. They are only called once the orchestrator has agreed."""

    async def connected(self, owner: str) -> set[str]:
        """The sources this person's bot can read."""

    async def useful(self, question: str, topics: list[RequestType]) -> list[RequestType]:
        """Those that could help with the question."""

    async def answer(
        self,
        owner: str,
        asker: str,
        name: str,
        question: str,
        sources: set[str],
        about: list[str] = (),
    ) -> BotAnswer:
        """`about`: the names of people below the owner, when it is about them."""

    async def review(
        self,
        question: str,
        answer: str,
        own: bool,
        closed: list[str] = (),
        unread: list[str] = (),
        evidence: str = "",
    ) -> Checked:
        """What the answer leaves open or in doubt. `own`: it is about the owner's own work. Only
        then does "there is none" settle anything. `closed` and `unread`: the sources that are not
        shared, and those that could not be read. `evidence`: the records it was made from."""

    async def problems(self, owner: str, sources: set[str]) -> list[str]:
        """What the owner has to repair before these can be read. Only for their own eyes."""

    async def talk(
        self,
        owner: str,
        asker: str,
        name: str,
        question: str,
        talk: list[Line],
        draft: str,
        sources: set[str],
    ) -> Told:
        """Goes on from the owner's last words. `sources`: where it may look something up."""

    async def combine(self, question: str, said: list[tuple[str, str]]) -> str:
        """One answer from what several people said, each with their name."""


class LegStore(Protocol):
    """The steps of questions that are passed along the team chart."""

    async def get(self, leg_id: str) -> Leg | None: ...

    async def tree(self, root: str) -> list[Leg]:
        """All steps of one question, the first one first."""

    async def begin(self, root: Leg) -> None: ...

    async def save(self, leg: Leg, children: Iterable[Leg] = ()) -> bool:
        """Both or neither. False if the step had already ended."""

    async def extend(self, root: str, until: datetime) -> None:
        """Another end for all of its steps that are still open."""

    async def forget(self, root: str) -> None: ...


class BotNetwork(Protocol):
    """Carries a question to another person's bot, and its reply back."""

    async def ask(
        self, requester: str, bot_id: str, question: str, leg: str = "", wanted: str = ""
    ) -> Reply:
        """`leg`: the step it belongs to, when it was passed on. `wanted`: see `BotRequest`."""

    async def ask_owner(
        self,
        requester: str,
        bot_id: str,
        question: str,
        topics: list[RequestType],
        key: str,
        leg: str = "",
        wanted: str = "",
        until: datetime | None = None,
    ) -> Reply:
        """The same key is never asked twice: it returns how that question stands. `until`: how
        long its owner has, which may be another time than before. A step has its own."""

    async def withdraw(self, requester: str, bot_id: str, key: str) -> None: ...


class Scorer(Protocol):
    """Says how well each choice fits, from 0 to 1. It never decides what is allowed."""

    @property
    def configured(self) -> bool: ...

    async def score(self, state: str, questions: dict[str, str]) -> dict[str, float]: ...
