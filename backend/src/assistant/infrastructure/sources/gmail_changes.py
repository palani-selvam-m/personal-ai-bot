"""Sending, drafting, sorting and deleting mail in the user's Gmail.

A model gets these tools only through `Gate` (agent/gate.py). `prepare` turns what it asked for
into exactly one thing: who gets the mail, and which message is answered, is looked up here once.
`perform` then does that and nothing else, at once or after the user's click.
"""

import asyncio
import base64
import re
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import getaddresses
from typing import Any, Literal

from googleapiclient.errors import HttpError
from langchain_core.tools import BaseTool, tool

from assistant.domain.entities.change import Change
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import MAX_TEXT
from assistant.infrastructure.sources.gmail import Gmail

MAX_PEOPLE = 25  # in one mail
PART = r"[^\s<>(){}\[\],;:\"\\@]+"
ADDRESS = re.compile(rf"{PART}@{PART}\.{PART}")
# Without folding: it would break up long message IDs, by which the thread is recognised.
WHOLE_LINES = SMTP.clone(max_line_length=998)
MAX_REFERENCES = 10
RECONNECT = (
    "Gmail was connected for reading only. The user has to disconnect Gmail on the page "
    "Connections, then connect it once more and allow it there."
)
TITLES = {
    "gmail_send": "Send a mail",
    "gmail_reply": "Reply to a mail",
    "gmail_draft": "Save a draft",
    "gmail_organize": "Sort a mail",
    "gmail_trash": "Move a mail to the trash",
}
SORTING = {
    "mark_read": ([], ["UNREAD"], "Mark as read"),
    "mark_unread": (["UNREAD"], [], "Mark as unread"),
    "star": (["STARRED"], [], "Star"),
    "unstar": ([], ["STARRED"], "Take the star away"),
    "archive": ([], ["INBOX"], "Archive"),
    "move_to_inbox": (["INBOX"], [], "Move to the inbox"),
}
HEADERS = ["From", "Reply-To", "To", "Cc", "Subject", "Message-ID", "References"]


def tools(gmail: Gmail) -> list[BaseTool]:
    def both(name: str, args: dict[str, Any]) -> str:
        return perform(gmail, name, prepare(gmail, name, args)[0])

    async def now(name: str, **args: Any) -> str:
        try:
            return await asyncio.to_thread(both, name, args)
        except DomainError as error:
            return f"Not done: {error}"
        except Exception as error:
            return f"Gmail did not confirm it, so look there and never repeat it. {error}"

    @tool
    async def gmail_send(to: list[str], subject: str, text: str, cc: list[str] | None = None):
        """Send a new mail from the user's Gmail. `to` and `cc` hold mail addresses, which must
        come from the user or from their mail or records, and are never guessed. To answer a mail,
        use gmail_reply. Files cannot be attached."""
        return await now("gmail_send", to=to, cc=cc, subject=subject, text=text)

    @tool
    async def gmail_reply(thread_id: str, text: str, reply_all: bool = False):
        """Answer the newest mail in a thread found by gmail_search. It goes to its sender, and
        with `reply_all` to everyone on it."""
        return await now("gmail_reply", thread_id=thread_id, text=text, reply_all=reply_all)

    @tool
    async def gmail_draft(
        text: str,
        to: list[str] | None = None,
        subject: str = "",
        cc: list[str] | None = None,
        thread_id: str = "",
        reply_all: bool = False,
    ):
        """Save a draft in the user's Gmail without sending it. With `thread_id` it answers that
        thread, and `to`, `cc` and `subject` are left out."""
        return await now(
            "gmail_draft", to=to, cc=cc, subject=subject, text=text, thread_id=thread_id,
            reply_all=reply_all,
        )  # fmt: skip

    @tool
    async def gmail_organize(
        thread_id: str,
        action: Literal["mark_read", "mark_unread", "star", "unstar", "archive", "move_to_inbox"],
    ):
        """Mark, star, archive or unarchive one thread found by gmail_search."""
        return await now("gmail_organize", thread_id=thread_id, action=action)

    @tool
    async def gmail_trash(thread_id: str):
        """Move one thread found by gmail_search to the trash, where Gmail keeps it 30 days."""
        return await now("gmail_trash", thread_id=thread_id)

    return [gmail_send, gmail_reply, gmail_draft, gmail_organize, gmail_trash]


async def describe(gmail: Gmail, name: str, args: dict[str, Any], kind: str) -> Change:
    """The change as it is kept, with what the card says about it."""
    exact, place, details = await asyncio.to_thread(prepare, gmail, name, args)
    title = TITLES[name]
    if name == "gmail_organize":
        title = SORTING[exact["action"]][2]
    text = exact.pop("text", "")
    return Change("gmail", name, exact, kind, title, place, details, text)


def prepare(
    gmail: Gmail, name: str, args: dict[str, Any]
) -> tuple[dict[str, Any], str, list[list[str]]]:
    """The exact arguments, and what a card says: the place and its details."""
    if not gmail.can_change:
        raise DomainError(RECONNECT)
    service = gmail.service()
    thread_id = str(args.get("thread_id") or "")
    last: dict[str, Any] = {}
    if thread_id:
        last = _thread(service, thread_id, gmail.account)
    if name in ("gmail_organize", "gmail_trash"):
        if not last:
            raise DomainError("Say which mail.")
        exact = {"thread_id": thread_id}
        if name == "gmail_organize":
            if args.get("action") not in SORTING:
                raise DomainError("Gmail has no such action here.")
            exact["action"] = args["action"]
        details = [["From", last["from"]], ["Mails in it", str(last["count"])]]
        return exact, last["subject"], details

    text = str(args.get("text") or "")
    if not text.strip():
        raise DomainError("The mail has no text.")
    if len(text) > MAX_TEXT:
        raise DomainError(f"The mail is longer than {MAX_TEXT} characters.")
    details = []
    if last:
        exact = _answer(last, gmail.account, bool(args.get("reply_all")))
        exact["thread_id"] = thread_id
        details.append(["Answers", f"{last['from']}: {last['snippet']}"])
    elif name == "gmail_reply":
        raise DomainError("Say which mail to answer.")
    else:
        subject = " ".join(str(args.get("subject") or "").split())
        exact = {"to": _addresses(args.get("to")), "cc": _addresses(args.get("cc"))}
        exact["subject"] = subject
        if name == "gmail_send":
            if not subject:
                raise DomainError("The mail has no subject.")
            new = [a for a in exact["to"] + exact["cc"] if not _written_before(service, a)]
            if new:
                details.append(["No earlier mail with", ", ".join(new)])
    if not exact["to"] and name != "gmail_draft":
        raise DomainError("The mail has nobody to go to.")
    if len(exact["to"]) + len(exact["cc"]) > MAX_PEOPLE:
        raise DomainError(f"A mail can go to {MAX_PEOPLE} people at most.")
    shown = [["Subject", exact["subject"] or "(no subject)"]]
    if exact["cc"]:
        shown.append(["Copy to", ", ".join(exact["cc"])])
    place = f"To {', '.join(exact['to'])}" if exact["to"] else "Nobody chosen yet"
    return {**exact, "text": text}, place, [*shown, *details]


def perform(gmail: Gmail, name: str, args: dict[str, Any]) -> str:
    """Raises DomainError if certainly nothing was done, and anything else if that is not known."""
    if not gmail.can_change:
        raise DomainError(RECONNECT)
    users = gmail.service().users()
    if name == "gmail_trash":
        _call(users.threads().trash(userId="me", id=args["thread_id"]))
        return "Moved to the trash in Gmail."
    if name == "gmail_organize":
        add, remove, _ = SORTING[args["action"]]
        body = {"addLabelIds": add, "removeLabelIds": remove}
        _call(users.threads().modify(userId="me", id=args["thread_id"], body=body))
        return "Done in Gmail."
    message = {"raw": _raw(args)}
    if args.get("thread_id"):
        message["threadId"] = args["thread_id"]
    draft = _call(users.drafts().create(userId="me", body={"message": message}))
    if name == "gmail_draft":
        return "Saved as a draft in Gmail."
    # A draft can be sent only once, so a connection that breaks and repeats cannot send it twice.
    try:
        sent = users.drafts().send(userId="me", body={"id": draft["id"]}).execute()
    except HttpError as error:
        if error.status_code == 404 or error.status_code >= 500:
            raise
        raise DomainError(f"{_refused(error)} The mail is among your drafts.") from error
    if not sent.get("id"):
        raise RuntimeError("Gmail did not say that it was sent.")
    return f"Sent to {', '.join([*args['to'], *args['cc']])}."


def _call(request: Any) -> dict[str, Any]:
    try:
        return request.execute()
    except HttpError as error:
        if error.status_code >= 500:
            raise
        raise DomainError(_refused(error)) from error


def _refused(error: HttpError) -> str:
    if error.status_code == 404:
        return "This mail is not in Gmail."
    if error.status_code == 429:
        return "Gmail gets too many requests at the moment. Try again later."
    return f"Google refused it ({error.status_code})."


def _thread(service: Any, thread_id: str, me: str) -> dict[str, Any]:
    """The newest message somebody else wrote, or else the user's own."""
    messages = _call(
        service.users().threads().get(
            userId="me", id=thread_id, format="metadata", metadataHeaders=HEADERS
        )
    )["messages"]  # fmt: skip
    read = [
        {
            **{key.lower(): "" for key in HEADERS},
            **{h["name"].lower(): h["value"] for h in m["payload"].get("headers", [])},
            "snippet": m.get("snippet", ""),
            "labels": m.get("labelIds", []),
        }
        for m in messages
    ]
    read = [m for m in read if not {"DRAFT", "TRASH"} & set(m["labels"])] or read
    others = [m for m in read if me not in _found(m["from"])]
    last = (others or read)[-1]
    return {**last, "subject": last["subject"] or "(no subject)", "count": len(read)}


def _answer(last: dict[str, Any], me: str, everyone: bool) -> dict[str, Any]:
    own = me in _found(last["from"])
    to = _found(last["to"]) if own else _found(last["reply-to"] or last["from"])
    also = [*([] if own else _found(last["to"])), *_found(last["cc"])] if everyone else []
    to = list(dict.fromkeys(a for a in to if a != me or not own))
    subject = last["subject"]
    return {
        "to": to,
        "cc": list(dict.fromkeys(a for a in also if a != me and a not in to)),
        "subject": subject if subject.lower().startswith("re:") else f"Re: {subject}",
        "in_reply_to": last["message-id"],
        "references": f"{last['references']} {last['message-id']}".split()[-MAX_REFERENCES:],
    }


def _found(header: str) -> list[str]:
    return [address.lower() for _, address in getaddresses([header]) if address]


def _addresses(value: Any) -> list[str]:
    """Checked one by one, because a mail that went to the wrong person cannot be taken back."""
    given = [value] if isinstance(value, str) else list(value or [])
    found = []
    for _, address in getaddresses([str(v) for v in given]):
        if not ADDRESS.fullmatch(address):
            raise DomainError(f"“{address or given[0]}” is not a mail address.")
        found.append(address.lower())
    return list(dict.fromkeys(found))


def _written_before(service: Any, address: str) -> bool:
    query = f"from:{address} OR to:{address}"
    found = _call(service.users().messages().list(userId="me", q=query, maxResults=1))
    return bool(found.get("messages"))


def _raw(args: dict[str, Any]) -> str:
    mail = EmailMessage(policy=WHOLE_LINES)
    for name, people in (("To", args["to"]), ("Cc", args["cc"])):
        if people:
            mail[name] = ", ".join(people)
    mail["Subject"] = args["subject"]
    if args.get("in_reply_to"):
        mail["In-Reply-To"] = args["in_reply_to"]
        mail["References"] = " ".join(args["references"])
    mail.set_content(args["text"])
    return base64.urlsafe_b64encode(mail.as_bytes()).decode()
