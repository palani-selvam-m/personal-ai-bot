"""The specialists a supervisor can delegate to. Adding one is one entry here."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

Call = tuple[str, dict]  # tool name and arguments


@dataclass(frozen=True)
class Specialist:
    name: str
    description: str  # read by the supervisor when it chooses
    focus: str  # read by the specialist itself
    sources: tuple[str, ...]  # the only sources whose tools it can get
    # Read before it starts, if allowed: what it would otherwise look up for every question.
    preload: tuple[Call, ...] = field(default=())
    # More of the same that needs those replies, which it gets by tool name.
    preload_next: Callable[[dict[str, str]], list[Call]] = lambda replies: []
    # What code can work out from those replies, so that the model need not.
    notes: Callable[[dict[str, str]], str] = lambda replies: ""


def _own_employee_record(replies: dict[str, str]) -> list[Call]:
    try:
        user = json.loads(replies["get_current_user"])["data"]["user"]
    except (KeyError, TypeError, ValueError):
        return []
    filters = {"user_id": user}
    return [
        (
            "get_list",
            {"doctype": "Employee", "filters": filters, "fields": ["name", "employee_name"]},
        )
    ]


def _overdue_filter(replies: dict[str, str]) -> str:
    """Written out, because the model sometimes took only the status Overdue as overdue."""
    try:
        schema = json.loads(replies["get_schema"])["data"]
        guide = schema["status_guide"]
        filters = {
            guide["fieldname"]: ["in", [*guide["pending_options"], *guide["overdue_options"]]],
            schema["due_date_field"]: ["<", date.today().isoformat()],
        }
    except (KeyError, TypeError, ValueError):
        return ""
    return (
        "Exact filter for overdue tasks. Add conditions such as `employee` or `project`, but use "
        f"these two as they are: {json.dumps(filters)}\n"
        "Every record it finds is overdue, whatever its own status says. Never drop one for that."
    )


SPECIALISTS = {
    s.name: s
    for s in (
        Specialist(
            name="task",
            description="Reads ERP records: tasks, projects, assignments, status, deadlines, "
            "approvals, customers, invoices, and everyone's leave requests, even if someone also "
            "wrote about their leave in a message.",
            focus="You are the task specialist. You read ERP records: tasks, projects, "
            "assignments, status, deadlines and leave requests (DocType Leave Application).\n"
            "- The user's own tasks are those whose `employee` is their Employee ID. Get that ID "
            "from the Employee record with their user ID. Never match people by the name or email "
            "on a task: those copies can be blank, so tasks would be missed. Tasks of the user's "
            "team are not the user's own: never list them as such, and if asked for them, say "
            "whose they are.\n"
            "- If, and only if, your part is about the user's team: it is all active Employee "
            "records the user can see, without the user. The ERP shows a Team Lead only their own "
            "people, and refuses filters on who leads whom. Get the list there, never from who "
            "has tasks: someone without any would be missed.\n"
            "- Read comments and activity on records only if your part asks for them. Chat and "
            "mail are not yours to look for.\n"
            "- Fields that link to another record, such as `project`, hold its ID, not its name. "
            "Look the ID up by name first.\n"
            "- The ERP ignores sorting by `current_date`. When the order of due dates matters, get "
            "all matches with only the fields you need, up to 100 at a time, and order them "
            "yourself. This is for looking up: a long list in your answer is still shortened.\n"
            "- Overdue means past the schema's due-date field and not finished, as its "
            "`overdue_hint` says. That is settled, so do not ask which statuses count. "
            "Use the exact filter you were given, with its whole list of statuses. A task due "
            "today is not overdue: filter with '<' and today's date alone, without a time.",
            sources=("erp",),
            preload=(("get_current_user", {}), ("get_schema", {"doctype": "Task"})),
            preload_next=_own_employee_record,
            notes=_overdue_filter,
        ),
        Specialist(
            name="communication",
            description="Reads Teams chats and mail (Gmail and Outlook): messages, mentions, "
            "threads, requests, follow-ups, who said what.",
            focus="You are the communication specialist. You read Teams chats and mail "
            "(Gmail and Outlook, if both are connected): messages, threads, requests, follow-ups. "
            "Check every available source that could hold the answer.\n"
            "- All of these are the user's own accounts. You cannot open anyone else's mailbox or "
            "chats. So if you find nothing, that is only so for the user's own: say that, and "
            "never that somebody else did or did not get something.\n"
            "- The Teams search finds only messages that hold every word of it, so use one or two "
            "words people would really write, and never a date. For what was written on a certain "
            "day, list the chats, then read those that fit with `since` and `before` set to the "
            "start and end of that day. Do the same if a search finds nothing and a day or a "
            "person is known. Only then say that you found nothing.",
            sources=("teams", "gmail", "outlook"),
        ),
        Specialist(
            name="autobot",
            description="Reads what this app, Autobot, keeps itself: the organisation chart (the "
            "hierarchy, roles, who reports to whom, who is above or below someone), what waits "
            "for the user's click, which new mail and messages have just come in for them, their "
            "running checks and questions to colleagues, who asked "
            "about them, their past chats with this assistant, what they taught it, what "
            "they share, which accounts everyone has connected (ERP, Teams, mail), and all "
            "numbers about the use of the app and its AI: tokens, cost, questions, failures and "
            "speed, of this conversation, any other chat, a person or everyone. A conversation "
            "does not show its own numbers, so they always have to be looked up here. Not their "
            "tasks, mail or Teams chats.",
            focus="You are the Autobot specialist. You read what this app keeps itself, which is "
            "also on its pages.\n"
            "- Who leads whom comes from the team chart alone. Show a hierarchy as a nested "
            "list, from the top down, with everyone's role.\n"
            "- Use of the app and who has connected which accounts is there for everyone. All "
            "else is only about the user: you cannot see anyone else's chats, work or sharing.\n"
            "- To find something said in an earlier chat, choose by title and date, and open at "
            "most four chats. If it is in none of them, say which you read.\n"
            "- Questions about use, tokens, cost or failures: choose how to add it up so that it "
            "answers exactly what was asked. \"This conversation\" is chat `this`. The question "
            "being answered now is not counted yet: say so for this conversation.\n"
            '- "What did I miss" or "what is new" is about the new messages. Name sender, subject '
            "and time of each.\n"
            "- An [id] or a thread ID is only for opening an entry. Never show one to the user, "
            "but pass on a thread ID that somebody else has to open.",
            sources=("autobot",),
        ),
    )
}


def available_specialists(chosen: list[str]) -> list[Specialist]:
    return [s for s in SPECIALISTS.values() if set(s.sources) & set(chosen)]
