"""What the card says about a change that waits, and carrying it out after the click.

No model takes part here: the chat, the people and the record's old values are looked up by code,
and exactly what was kept is then called, once.
"""

import asyncio
import html
import json
import re
from collections.abc import AsyncIterator, Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from langchain_core.tools import BaseTool

from assistant.application.ports.jobs import Refused
from assistant.domain.entities.action import Outcome
from assistant.domain.entities.change import Change
from assistant.domain.errors import DomainError
from assistant.domain.policies.control import GATEWAY, named, parsed
from assistant.infrastructure.sources import erp_actions, gmail_changes, teams_messages
from assistant.infrastructure.sources.erp_actions import ErpRefused
from assistant.infrastructure.sources.gmail import Gmail
from assistant.infrastructure.sources.mcp import McpSources

LIST = "get_list"
GROUP, MESSAGE = "teams_get_group_info", "teams_get_message"
TITLES = {
    "teams_send_message": "Send a message",
    "teams_reply_to_message": "Reply to a message",
    "teams_edit_message": "Edit your message",
    "teams_delete_message": "Delete your message",
    "teams_add_reaction": "React to a message",
    "teams_remove_reaction": "Remove your reaction",
    "teams_mark_read": "Mark a chat as read",
    "teams_create_group_chat": "Create a group",
    "teams_rename_group": "Rename a group",
    "teams_add_group_member": "Add someone to a group",
    "teams_remove_group_member": "Remove someone from a group",
    "teams_leave_group": "Leave a group",
    "teams_download_file": "Save a file on the computer that runs this app",
    "teams_logout": "Sign out of Teams",
    "create_doc": "Create a record",
    "update_doc": "Change a record",
    "assign_doc": "Assign a record",
    "attach_file": "Attach a file to a record",
    "request_upload_ticket": "Prepare a file upload",
    "apply_workflow": "Approve or reject a record",
}
NAMES = {
    "emoji": "Reaction", "topic": "Group name", "member": "Person", "members": "People",
    "action": "Step", "expected_state": "Current status", "args": "With",
}  # fmt: skip
APPS = {"teams": "Teams", "erp": "the ERP"}
CHECK_ERP = "Check the ERP before trying again."
SENDS = ("teams_send_message", "teams_reply_to_message")
RECORD = ("name", "docname")  # how tools call the ID of a record
FIELD = re.compile(r"[a-z][a-z0-9_]*")
MAX_COMPARED = 12  # fields read one by one
SHOWN = 500  # characters of one value
MAX_NAMED = 8


async def describe(
    tools: Mapping[str, BaseTool], connector: str, tool: str, args: dict, kind: str
) -> Change:
    """The change as it is kept. Raises if there certainly is no such record."""
    real, given = named(tool, args)
    if real in tools:  # the same without the gateway
        tool, args = real, given
    title = TITLES.get(real) or real.removeprefix("teams_").replace("_", " ").capitalize()
    if connector == "teams":
        text = ""
        if tool != GATEWAY and isinstance(args.get("text"), str):
            args = dict(args)
            text = args.pop("text")
        place, details, checked = await _in_teams(tools, given)
        return Change(connector, tool, args, kind, title, place, details, text, checked)
    place, details, checked, before = await _in_erp(tools, tool, args)
    return Change(connector, tool, args, kind, title, place, details, "", checked, before)


async def _in_teams(
    tools: Mapping[str, BaseTool], args: dict[str, Any]
) -> tuple[str, list[list[str]], bool]:
    place, people, checked = "", {}, True
    chat = args.get("conversationId")
    if chat:
        try:
            info = await teams_messages.call(tools, GROUP, conversationId=chat)
            members = info["members"]
            people = {m["mri"]: "you" if m.get("isMe") else m["name"] for m in members}
            place = _chat(info.get("topic"), members)
        except Exception:
            place, checked = str(chat), False
    details = []
    if chat and args.get("messageId"):
        try:
            message = await teams_messages.call(
                tools, MESSAGE, conversationId=chat, messageId=args["messageId"]
            )
            said = f"{message.get('from') or 'Unknown'}: {message.get('text') or '(no text)'}"
            details.append(["The message", _cut(said)])
        except Exception:
            checked = False
    for name, value in args.items():
        if name in ("conversationId", "messageId", "text", "mentionRecipient", "index"):
            continue
        if name == "mentionEveryone":
            if value:
                details.append(["Notifies", "everyone in the group"])
            continue
        if name in ("member", "members"):
            ids = value if isinstance(value, list) else [value]
            checked = checked and all(people.get(i) for i in ids)
            value = ", ".join(people.get(i) or f"name not known ({i})" for i in ids)
        details.append([_label(name), _shown(value)])
    return place, details, checked


def _chat(topic: str | None, members: list[dict]) -> str:
    others = [m["name"] or "someone without a name" for m in members if not m.get("isMe")]
    listed = ", ".join(others[:MAX_NAMED])
    if len(others) > MAX_NAMED:
        listed += f" and {len(others) - MAX_NAMED} more"
    if topic:
        return f"{topic} ({len(members)} people: {listed})"
    return listed or "Only you"


async def _in_erp(
    tools: Mapping[str, BaseTool], tool: str, args: dict[str, Any]
) -> tuple[str, list[list[str]], bool, str]:
    doctype, name = _record_of(args)
    new: dict[str, Any] = {}
    for key, value in args.items():
        value = parsed(value)
        if key in ("doctype", *RECORD):
            continue
        new |= value if isinstance(value, dict) else {key: value}
    row: dict[str, Any] = {}
    checked, place = tool == "create_doc" or not doctype, doctype
    if name:
        checked = True
        place = f"{doctype} {name}".strip()
        asked = [f for f in new if FIELD.fullmatch(f)]
        try:
            row = await _record(tools, doctype, name, asked)
        except ErpRefused:
            raise
        except Exception:
            checked = False
        about = [str(row[f]) for f in ("subject", "project_name", "employee_name") if row.get(f)]
        place += f": {', '.join(about)}" if about else ""
    details = [
        [_label(f), _shown(v) + (f" (now {_shown(row[f]) or 'empty'})" if f in row else "")]
        for f, v in new.items()
    ]
    return place, details, checked, str(row.get("modified") or "")


def _record_of(args: Mapping[str, Any]) -> tuple[str, str]:
    name = next((args[key] for key in RECORD if args.get(key)), "")
    return str(args.get("doctype") or ""), str(name)


async def _record(
    tools: Mapping[str, BaseTool], doctype: str, name: str, asked: list[str]
) -> dict[str, Any]:
    """With as many of these fields as the ERP gives: some doctypes lack some of them."""
    about = {
        "Task": ["subject", "employee_name"],
        "Project": ["project_name"],
        "Leave Application": ["employee_name"],
    }.get(doctype, [])
    rows = None
    for fields in ([*about, *asked], about, []):
        try:
            rows = await erp_actions.call(
                tools,
                LIST,
                doctype=doctype,
                filters=[["name", "=", name]],
                fields=list(dict.fromkeys(["name", "modified", *fields])),
                limit=1,
            )
            break
        except ErpRefused:
            continue
    if rows is None:
        raise LookupError(name)  # it does not say whether there is one
    if not rows:
        raise ErpRefused(f"{doctype} {name} was not found.")
    return rows[0]


def _label(name: str) -> str:
    return NAMES.get(name) or name.replace("_", " ").capitalize()


def _shown(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict | list):
        value = json.dumps(value, ensure_ascii=False, default=str)
    return _cut(str(value))


def _cut(text: str) -> str:
    return text if len(text) <= SHOWN else f"{text[: SHOWN - 1]}…"


class ChangeRunner:
    """Carries out what the owner confirmed, one after another. Never raises, never tries twice."""

    def __init__(self, mcp: McpSources, gmail: Gmail | None = None) -> None:
        self._mcp = mcp
        self._gmail = gmail

    async def run(self, changes: list[Change]) -> AsyncIterator[tuple[Change, Outcome]]:
        for connector in dict.fromkeys(c.connector for c in changes):
            mine = [c for c in changes if c.connector == connector]
            if connector == "gmail":
                for change in mine:
                    yield change, await self._in_gmail(change)
                continue
            done: set[str] = set()
            moved: dict[tuple, str] = {}
            sent = False
            try:
                names = {LIST, *(c.tool for c in mine)}
                async with self._mcp.tools_for_actions(connector, names) as found:
                    tools = {tool.name: tool for tool in found}
                    for change in mine:
                        if connector == "teams":
                            if sent and change.tool in SENDS:
                                await asyncio.sleep(teams_messages.PAUSE)
                            sent = sent or change.tool in SENDS
                            outcome = await self._in_teams(tools, change)
                        else:
                            outcome = await self._in_erp(tools, change, moved)
                        done.add(change.id)
                        yield change, outcome
            except Exception as error:
                # Each handles its own failures, so this was the connection, between two of them.
                for change in mine:
                    if change.id not in done:
                        text = f"Failed: couldn't connect to {APPS[connector]}. {error}"
                        yield change, Outcome("failed", text)

    async def _in_gmail(self, change: Change) -> Outcome:
        args = {**change.args, "text": change.text}
        try:
            done = await asyncio.to_thread(
                gmail_changes.perform, self._gmail, change.tool, args
            )
        except DomainError as error:
            return Outcome("failed", f"Failed: {error}")
        except Exception as error:
            return Outcome("unknown", f"{_unconfirmed('Gmail')} {_said(error)}")
        return Outcome("done", done)

    async def _in_teams(self, tools: dict[str, BaseTool], change: Change) -> Outcome:
        args = {**change.args, "text": change.text} if change.text else change.args
        try:
            reply = await teams_messages.call(tools, change.tool, **args)
        except Refused as error:
            return Outcome("failed", f"Failed: {error}")
        except Exception as error:
            return Outcome("unknown", f"{_unconfirmed('Teams')} {_said(error)}")
        if change.tool in SENDS and not (isinstance(reply, dict) and reply.get("sent")):
            return Outcome("unknown", _unconfirmed("Teams"))
        return Outcome("done", "Done in Teams.")

    async def _in_erp(
        self, tools: dict[str, BaseTool], change: Change, moved: dict[tuple, str]
    ) -> Outcome:
        if change.tool not in tools:
            return Outcome("failed", f"Failed: the ERP no longer offers {change.tool}.")
        doctype, name = _record_of(change.args)
        key = doctype, name, change.before
        if change.before:
            try:
                now = str((await _record(tools, doctype, name, []))["modified"])
            except Exception as error:
                return Outcome("failed", f"Failed: couldn't read the record. {_said(error)}")
            # An earlier change on the same card may have touched it: that was the owner's own.
            if now not in (change.before, moved.get(key)):
                return Outcome("failed", erp_actions.EDITED)
        try:
            made = await erp_actions.call(tools, change.tool, **change.args)
        except ErpRefused as error:
            return Outcome("failed", f"Rejected by the ERP: {error}")
        except Exception as error:
            return Outcome("unknown", f"{_unconfirmed('The ERP')} {_said(error)}")
        seen = await read_back(tools, change.tool, change.args, made)
        if change.before and seen.modified:  # otherwise a second change of it is refused
            moved[key] = seen.modified
        created = made.get("name") if isinstance(made, dict) and not name else ""
        done = f"Done in the ERP: {created}." if created else "Done in the ERP."
        return Outcome("done", f"{done} {seen.text}") if seen.fine else Outcome(
            "unknown", f"The ERP accepted this, but {seen.text}"
        )


def _unconfirmed(app: str) -> str:
    place = app.replace("The", "the")
    return f"{app} didn't confirm this. Check {place} before trying again."


@dataclass(frozen=True)
class Seen:
    """What the ERP shows after a change. Its own reply only says that it took the request."""

    fine: bool
    text: str  # one sentence, or the end of "The ERP accepted this, but"
    modified: str = ""


async def read_back(
    tools: Mapping[str, BaseTool], tool: str, args: Mapping[str, Any], made: Any = None
) -> Seen:
    """Looks the record up again and compares it with what was asked for. Never raises, and never
    changes anything."""
    if tool == "request_upload_ticket":
        return Seen(True, "No record was changed by this.")
    doctype, name = _record_of(args)
    if not name and isinstance(made, dict):
        name = str(made.get("name") or "")
        doctype = doctype or str(made.get("doctype") or "")
    if not doctype or not name:
        return Seen(False, f"it didn't say which record, so the result is unverified. {CHECK_ERP}")
    wanted = _wanted(args) if tool in ("create_doc", "update_doc") else {}
    gone = tool.startswith(("delete", "remove")) and tool.endswith("doc")
    try:
        row, unread = await _shown_now(tools, doctype, name, wanted)
    except ErpRefused:
        if gone:
            return Seen(True, "Verified: it's no longer there.")
        return Seen(False, f"{doctype} {name} can't be found there now. {CHECK_ERP}")
    except Exception as error:
        return Seen(False, f"the result couldn't be verified. {CHECK_ERP} {_said(error)}")
    modified = str(row.get("modified") or "")
    if gone:
        return Seen(False, f"{doctype} {name} is still there. {CHECK_ERP}", modified)
    other = [
        f"{_label(field)} shows {_shown(row[field]) or 'nothing'} instead of {_shown(value)}"
        for field, value in wanted.items()
        if field in row and not _alike(row[field], value)
    ]
    if other:
        return Seen(False, f"{'; '.join(other)}. {CHECK_ERP}", modified)
    if tool == "apply_workflow":
        before = args.get("expected_state")
        state = str(row.get("workflow_state") or row.get("status") or "")
        if before and state == before:
            return Seen(False, f"the record still shows {state}. {CHECK_ERP}", modified)
        if state:
            return Seen(True, f"Verified: the status is now {state}.", modified)
    left = [_label(field) for field in wanted if field in unread]
    if len(left) == len(wanted):
        what = f"Couldn't verify {', '.join(left)}" if left else "Details weren't compared"
        return Seen(True, f"The record exists. {what}.", modified)
    text = "Verified: the change was applied."
    if left:
        text += f" Couldn't verify {', '.join(left)}."
    return Seen(True, text, modified)


def _wanted(args: Mapping[str, Any]) -> dict[str, Any]:
    wanted: dict[str, Any] = {}
    for key, value in args.items():
        value = parsed(value)
        if key not in ("doctype", *RECORD):
            wanted |= value if isinstance(value, dict) else {key: value}
    return {field: value for field, value in wanted.items() if field not in ("doctype", *RECORD)}


async def _shown_now(
    tools: Mapping[str, BaseTool], doctype: str, name: str, wanted: Mapping[str, Any]
) -> tuple[dict[str, Any], set[str]]:
    """The record with these fields, and those that cannot be compared: lists of rows, and what
    the ERP does not give. If it refuses all at once, they are asked for one by one."""
    simple = [
        f for f, v in wanted.items() if FIELD.fullmatch(f) and not isinstance(v, dict | list)
    ]

    async def read(fields: list[str]) -> dict[str, Any]:
        rows = await erp_actions.call(
            tools, LIST, doctype=doctype, filters=[["name", "=", name]],
            fields=list(dict.fromkeys(["name", "modified", *fields])), limit=1,
        )  # fmt: skip
        if not rows:
            raise ErpRefused(f"{doctype} {name} was not found.")
        return rows[0]

    row = await read([])  # that it is there at all
    try:
        row |= await read(simple or ["workflow_state", "status"])
    except ErpRefused:
        for field in simple[:MAX_COMPARED] or ["workflow_state", "status"]:
            with suppress(ErpRefused):
                row |= await read([field])
    return row, {f for f in wanted if f not in row}


def _alike(shown: Any, wanted: Any) -> bool:
    """The ERP writes some values in its own way: 1 for yes, 8.0 for 8, a time after a date."""

    def plain(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, bool):
            return str(int(value))
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(value))).split())
        try:
            return f"{float(text):g}" if len(text) < 16 else text
        except ValueError:
            return text.casefold()

    one, other = plain(shown), plain(wanted)
    if one == other or {one, other} == {"", "0"}:
        return True
    date = re.compile(r"\d{4}-\d{2}-\d{2}")
    days = date.match(one), date.match(other)
    if all(days) and (len(one) == 10 or len(other) == 10):
        return days[0].group() == days[1].group()
    # A time can come back with seconds or parts of them.
    return bool(all(days)) and one[:16].replace("t", " ") == other[:16].replace("t", " ")


def _said(error: Exception) -> str:
    return (str(error) or type(error).__name__)[:300]
