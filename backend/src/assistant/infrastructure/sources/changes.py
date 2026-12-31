"""What the card says about a change that waits, and carrying it out after the click.

No model takes part here: the chat, the people and the record's old values are looked up by code,
and exactly what was kept is then called, once.
"""

import asyncio
import json
import re
from collections.abc import AsyncIterator, Mapping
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
    "teams_remove_reaction": "Take back your reaction",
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
    "apply_workflow": "Decide a record",
}
NAMES = {
    "emoji": "Reaction", "topic": "Group name", "member": "Person", "members": "People",
    "action": "Step", "expected_state": "State now", "args": "With",
}  # fmt: skip
SENDS = ("teams_send_message", "teams_reply_to_message")
RECORD = ("name", "docname")  # how tools call the ID of a record
FIELD = re.compile(r"[a-z][a-z0-9_]*")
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
                        text = f"Not done: no connection. {error}"
                        yield change, Outcome("failed", text)

    async def _in_gmail(self, change: Change) -> Outcome:
        args = {**change.args, "text": change.text}
        try:
            done = await asyncio.to_thread(
                gmail_changes.perform, self._gmail, change.tool, args
            )
        except DomainError as error:
            return Outcome("failed", f"Not done: {error}")
        except Exception as error:
            return Outcome("unknown", f"Gmail did not confirm it. Look there first. {_said(error)}")
        return Outcome("done", done)

    async def _in_teams(self, tools: dict[str, BaseTool], change: Change) -> Outcome:
        args = {**change.args, "text": change.text} if change.text else change.args
        try:
            reply = await teams_messages.call(tools, change.tool, **args)
        except Refused as error:
            return Outcome("failed", f"Not done: {error}")
        except Exception as error:
            return Outcome("unknown", f"Teams did not confirm it. Look there first. {_said(error)}")
        if change.tool in SENDS and not (isinstance(reply, dict) and reply.get("sent")):
            return Outcome("unknown", "Teams did not say that it was sent. Look there first.")
        return Outcome("done", "Done in Teams.")

    async def _in_erp(
        self, tools: dict[str, BaseTool], change: Change, moved: dict[tuple, str]
    ) -> Outcome:
        if change.tool not in tools:
            return Outcome("failed", f"Not done: the ERP does not offer {change.tool} any more.")
        doctype, name = _record_of(change.args)
        key = doctype, name, change.before
        if change.before:
            try:
                now = str((await _record(tools, doctype, name, []))["modified"])
            except Exception as error:
                return Outcome("failed", f"Not done: the record could not be read. {_said(error)}")
            # An earlier change on the same card may have touched it: that was the owner's own.
            if now not in (change.before, moved.get(key)):
                return Outcome(
                    "failed", "Not done: it was edited after I checked it. Ask me to check again."
                )
        try:
            made = await erp_actions.call(tools, change.tool, **change.args)
        except ErpRefused as error:
            return Outcome("failed", f"The ERP refused: {error}")
        except Exception as error:
            text = f"The ERP did not confirm it. Look there first. {_said(error)}"
            return Outcome("unknown", text)
        if change.before:
            try:
                moved[key] = str((await _record(tools, doctype, name, []))["modified"])
            except Exception:
                pass  # then a second change of the same record is refused
        created = made.get("name") if isinstance(made, dict) and not name else ""
        return Outcome("done", f"Done in the ERP: {created}." if created else "Done in the ERP.")


def _said(error: Exception) -> str:
    return (str(error) or type(error).__name__)[:300]
