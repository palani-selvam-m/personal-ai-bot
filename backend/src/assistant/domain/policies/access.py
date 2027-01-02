"""What one person's bot may ask about another. Anything not listed is denied.

This covers requests between people. ERP records are also restricted by ERP itself, which
each person reaches with their own sign-in.
"""

from datetime import timedelta
from enum import StrEnum

from assistant.domain.policies.goal import REST, is_marked


class RequestType(StrEnum):
    TASK_STATUS = "task_status"
    MESSAGES_SUMMARY = "messages_summary"
    MAIL_SUMMARY = "mail_summary"
    VIEW_ATTENDANCE = "view_attendance"
    APPROVE_ATTENDANCE = "approve_attendance"
    REQUEST_ATTENDANCE = "request_attendance"
    ATTENDANCE_STATUS = "attendance_status"  # of the asker's own request
    QUESTION = "question"


class Relation(StrEnum):
    """Where the person asking stands to the person asked about."""

    ABOVE = "above"
    BELOW = "below"


class Sharing(StrEnum):
    OFF = "off"
    ASK = "ask"  # the owner approves each request
    ALLOW = "allow"


class Outcome(StrEnum):
    ALLOWED = "allowed"
    DENIED = "denied"
    NEEDS_OWNER = "needs_owner"  # waits for the person asked about
    NEEDS_HUMAN = "needs_human"  # an action: the asker does it themselves, not their bot


PERMITTED: dict[Relation, frozenset[RequestType]] = {
    Relation.ABOVE: frozenset(
        {
            RequestType.TASK_STATUS,
            RequestType.MESSAGES_SUMMARY,
            RequestType.MAIL_SUMMARY,
            RequestType.VIEW_ATTENDANCE,
            RequestType.APPROVE_ATTENDANCE,
            RequestType.QUESTION,
        }
    ),
    # Nobody reads upwards.
    Relation.BELOW: frozenset(
        {RequestType.REQUEST_ATTENDANCE, RequestType.ATTENDANCE_STATUS, RequestType.QUESTION}
    ),
}

# What each owner controls, and where it starts. Nothing from messages or mail leaves before its
# owner has read it, unless they choose otherwise.
SHARING_DEFAULTS: dict[RequestType, Sharing] = {
    RequestType.TASK_STATUS: Sharing.ALLOW,
    RequestType.MESSAGES_SUMMARY: Sharing.ASK,
    RequestType.MAIL_SUMMARY: Sharing.ASK,
}

# The connected sources behind each of them.
SOURCES: dict[RequestType, tuple[str, ...]] = {
    RequestType.TASK_STATUS: ("erp",),
    RequestType.MESSAGES_SUMMARY: ("teams",),
    RequestType.MAIL_SUMMARY: ("gmail", "outlook"),
}
LABELS: dict[RequestType, str] = {
    RequestType.TASK_STATUS: "ERP",
    RequestType.MESSAGES_SUMMARY: "Teams",
    RequestType.MAIL_SUMMARY: "email",
}

# Who may skip the people in between, with a click of their own. Never upwards.
MAY_ASK_DIRECTLY = frozenset({"ceo", "spm", "pm"})

MAX_PEOPLE = 50  # for one message
MAX_AT_ONCE = 10  # more than these need a click first: each of them can cost an answer
MAX_FOUND = 5  # chosen by a model, when the user named nobody
CALLS_PER_PERSON = 4  # AI calls that asking one person's bot comes to, roughly
MAX_AI_CALLS = 200  # for one question that is passed on: what MAX_PEOPLE come to
MAX_WORKING = 5  # bots at a time, for questions that are passed on
MAX_WORKING_FREE = 2  # on the free AI plan, which more would only keep waiting
MAX_WAITING = 10  # questions from one person that wait for the same owner
MAX_TEXT = 4000
MAX_TALK = 10  # messages of an owner to their assistant about one question: each costs an answer
QUESTION_TIME = timedelta(minutes=5)  # for everyone asked together
ANSWER_TIME = timedelta(minutes=2)  # for one person's bot
MOST_TIME = timedelta(minutes=20)  # for either, with the wait for a turn at the AI
OWNER_TIME = timedelta(days=1)  # to decide on a question, unless the asker chose another time
KEEP_EXCHANGE = timedelta(days=30)  # what was asked and said, for the owner to read, like chats
KEEP_ANSWER = timedelta(days=7)  # for the asker's bot to pick it up


def may_put(outcomes: dict[RequestType, Outcome], topic: RequestType) -> bool:
    """Whether the owner may be asked. Not if they share nothing at all with this person."""
    if topic is RequestType.QUESTION:
        return any(o in (Outcome.NEEDS_OWNER, Outcome.ALLOWED) for o in outcomes.values())
    return outcomes.get(topic) in (Outcome.NEEDS_OWNER, Outcome.ALLOWED)


def worded(question: str, wanted: str) -> str:
    """What is asked of one bot. `wanted` is the same message, with what is answered marked."""
    if not wanted:
        return question
    if is_marked(wanted):
        return REST + wanted
    # A list of parts, as questions from before the marks still have it.
    return (
        f"Answer only this:\n{wanted}\n\n"
        f"It is part of the following question. Do not answer the rest of it.\n{question}"
    )


FOR_EACH = (
    "\n\n(This went to everyone in a team. Only the own part of the person asked is wanted here: "
    "the others are asked themselves.)"
)


def for_each(question: str) -> str:
    """What one person of a team is asked. Without this, the work of the others would count as
    missing from their answer."""
    text = question + FOR_EACH
    return text if len(text) <= MAX_TEXT else question


def decide(relation: Relation | None, request: RequestType, sharing: Sharing | None) -> Outcome:
    if relation is None or request not in PERMITTED[relation]:
        return Outcome.DENIED
    if request is RequestType.APPROVE_ATTENDANCE:
        return Outcome.NEEDS_HUMAN
    if request in SHARING_DEFAULTS:
        chosen = sharing or SHARING_DEFAULTS[request]
        if chosen is Sharing.OFF:
            return Outcome.DENIED
        if chosen is Sharing.ASK:
            return Outcome.NEEDS_OWNER
    return Outcome.ALLOWED
