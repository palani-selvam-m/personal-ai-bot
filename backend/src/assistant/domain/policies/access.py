"""What one person's bot may ask about another. Anything not listed is denied.

This covers requests between people. ERP records are also restricted by ERP itself, which
each person reaches with their own sign-in.
"""

from enum import StrEnum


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

# What each owner controls, and where it starts. Messages and mail start closed.
SHARING_DEFAULTS: dict[RequestType, Sharing] = {
    RequestType.TASK_STATUS: Sharing.ALLOW,
    RequestType.MESSAGES_SUMMARY: Sharing.OFF,
    RequestType.MAIL_SUMMARY: Sharing.OFF,
}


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
