"""Work that goes on after the answer: asking people, watching a record, repeating a question."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from assistant.domain.entities.timeline import Step

Status = Literal["waiting", "running", "done", "failed", "cancelled", "dismissed", "expired"]
MessageState = Literal["sending", "sent", "failed", "unknown", "received"]
Report = Literal["always", "new", "once"]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


@dataclass(frozen=True)
class Person:
    name: str  # as Teams shows it
    chat_id: str  # their one-to-one chat with the user


@dataclass(frozen=True)
class Reminder:
    at: datetime
    text: str


@dataclass(frozen=True)
class Ask:
    """Sends the message to each person, reminds those who stay silent, and reports the replies."""

    people: list[Person]
    message: str
    deadline: datetime
    reminders: list[Reminder] = field(default_factory=list)
    hours: int = 0  # chosen as a length, which then counts from the click. 0: until `deadline`


@dataclass(frozen=True)
class Watch:
    """Reads one ERP record from time to time and tells the user when its state is right."""

    doctype: str
    record: str
    title: str
    person: str
    from_state: str
    targets: list[str]  # any of these; empty means any other state
    until: datetime
    only_at_end: bool = False  # look once, at `until`


@dataclass(frozen=True)
class Schedule:
    """Asks the assistant the same question every week."""

    question: str
    days: list[Weekday]
    time: str  # "10:00", in the user's time zone


@dataclass(frozen=True)
class Poll:
    """Puts any request to the assistant again and again, and tells the user what came of it.

    With neither `every` nor `cron` it is looked at once, at `until`.
    """

    question: str
    every: int = 0  # minutes
    cron: list[str] = field(default_factory=list)  # any of these times, in the user's time zone
    timing: str = ""  # `cron` in the user's words. Only for showing
    until: datetime | None = None
    report: Report = "new"  # each time, only what is new, or the first find, which ends it


@dataclass(frozen=True)
class Colleague:
    """Puts a question to another person, whose assistant drafts an answer for them to send."""

    person: str
    user_id: str
    question: str
    topics: list[str]  # where to look; they decide on each of these
    deadline: datetime
    wanted: str = ""  # the question with what is answered marked
    hours: int = 0  # chosen as a length, which then counts from the click. 0: until `deadline`


@dataclass(frozen=True)
class Target:
    """Someone further down than one step."""

    person: str
    user_id: str
    through: list[str]  # the names of those in between, from the top


@dataclass(frozen=True)
class Chain:
    """Passes a question along the team chart, or straight to them if the user chooses that."""

    question: str
    people: list[Target]
    deadline: datetime
    direct: bool = False
    wanted: str = ""  # the question with what the asker's own sources answer marked
    team: bool = False  # everyone of a team, each for themselves, with one report by each lead
    hours: int = 0  # chosen as a length, which then counts from the click. 0: until `deadline`


@dataclass(frozen=True)
class Recipient:
    """Someone who is to be told something, and the ERP records of theirs that it is about."""

    person: str
    user_id: str = ""  # empty: not known here
    through: list[str] = field(default_factory=list)  # those in between, from the top
    about: list[str] = field(default_factory=list)
    why_not: str = ""  # they cannot be told, and this is why


@dataclass(frozen=True)
class Notice:
    """Puts a message before several people, who confirm it or reply. No AI takes part."""

    message: str
    people: list[Recipient]
    deadline: datetime
    others: list[Recipient] = field(default_factory=list)  # found, but they cannot be told
    direct: bool = False  # skips those in between
    hours: int = 0  # chosen as a length, which then counts from the click. 0: until `deadline`

    def key(self, job_id: str, person: Recipient) -> str:
        """Each of them has a way of their own along the chart."""
        return f"{job_id} {person.user_id}"

    def text_for(self, person: Recipient) -> str:
        """Everyone reads only about their own records."""
        if not person.about:
            return self.message
        return f"{self.message}\n\nThis is about:\n" + "\n".join(f"- {a}" for a in person.about)


Details = Ask | Watch | Schedule | Colleague | Chain | Poll | Notice


@dataclass(frozen=True)
class JobMessage:
    """One message sent for a job, or received in reply."""

    chat_id: str
    person: str
    text: str
    state: MessageState
    at: datetime
    step: int = 0  # 0 is the question, 1 and up the reminders
    note: str = ""  # why it was not sent


@dataclass(frozen=True)
class Job:
    """Prepared by the assistant. It only starts once the user confirms it on the page."""

    title: str
    details: Details
    status: Status = "waiting"
    progress: str = ""  # how it is going, for the user
    result: str = ""  # what came of it, or of the latest run
    unseen: bool = False  # there is a result the user has not looked at
    messages: list[JobMessage] = field(default_factory=list)
    conversation_id: str = ""
    id: str = ""
    created_at: datetime | None = None
    decided_at: datetime | None = None
    finished_at: datetime | None = None
    checked_at: datetime | None = None  # when a running one was last looked at
    next_at: datetime | None = None  # and when it will be again
    trace: str = ""  # of the question it was prepared for
    steps: list[Step] = field(default_factory=list)  # the way of a question along the chart
    told: str = ""  # what a regular check has told the user so far
    misses: int = 0  # its checks in a row that failed
    looked_at: datetime | None = None  # its last check that worked
