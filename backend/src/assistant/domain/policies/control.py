"""What someone's own bot may do with a connector. Decided here, never by a model.

Every use of a tool is reading, a change, or a final step. Its owner chooses one of three levels
for each connector, which settle the last two.
What the ERP or Teams itself forbids stays forbidden: these rules can only narrow it.
"""

import json
from collections.abc import Iterator, Mapping
from enum import StrEnum
from typing import Any

from assistant.domain.policies.access import Sharing


class Kind(StrEnum):
    READ = "read"
    CHANGE = "change"
    FINAL = "final"  # cannot simply be undone, or decides something


class Who(StrEnum):
    """For whom the bot works at the moment."""

    OWNER = "owner"
    COLLEAGUE = "colleague"
    CHECK = "check"  # a scheduled run: the owner is not there


class Level(StrEnum):
    """What the page offers. A final step at once is not among them."""

    LOOK = "look"  # only read
    ASK = "ask"  # everything waits for a click
    SOME = "some"  # only final steps wait


# `ALLOW` is "at once" here.
LEVELS: dict[Level, dict[Kind, Sharing]] = {
    Level.LOOK: {Kind.CHANGE: Sharing.OFF, Kind.FINAL: Sharing.OFF},
    Level.ASK: {Kind.CHANGE: Sharing.ASK, Kind.FINAL: Sharing.ASK},
    Level.SOME: {Kind.CHANGE: Sharing.ALLOW, Kind.FINAL: Sharing.ASK},
}
START = Level.SOME
CONTROLLED = ("teams", "erp", "gmail")
MAX_HELD = 50  # on one card, as many as people in one message

# Our own list comes before what a server says about its tools: a label is only a hint.
OURS: dict[str, Kind] = {
    **dict.fromkeys(
        ("teams_status", "gmail_search", "gmail_read_thread",
         "outlook_search", "outlook_read_thread"),
        Kind.READ,
    ),
    **dict.fromkeys(
        (
            "teams_mark_read", "teams_add_reaction", "teams_remove_reaction", "teams_send_message",
            "teams_reply_to_message", "teams_edit_message", "teams_create_group_chat",
            "teams_rename_group", "teams_add_group_member", "teams_download_file",
            "create_doc", "update_doc", "assign_doc", "attach_file", "request_upload_ticket",
            "gmail_draft", "gmail_organize",
        ),
        Kind.CHANGE,
    ),
    **dict.fromkeys(
        (
            "teams_delete_message", "teams_remove_group_member", "teams_leave_group",
            "teams_login", "teams_logout", "apply_workflow",
            # A sent mail reaches people outside and cannot be taken back.
            "gmail_send", "gmail_reply", "gmail_trash",
        ),
        Kind.FINAL,
    ),
}  # fmt: skip
GATEWAY = "teams_do"  # runs any Teams action, named in its arguments
# Setting one of these decides a record, whatever the tool is called.
STATE_FIELDS = {"status", "workflow_state", "docstatus"}
NEW_STATES = {"", "0", "draft", "open"}  # how a new record starts anyway


def named(tool: str, args: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """The tool and arguments that are really meant, when it goes through a gateway."""
    if tool != GATEWAY:
        return tool, dict(args)
    inner = parsed(args.get("args"))
    action = str(args.get("action") or "").removeprefix("teams_")
    return f"teams_{action}", dict(inner) if isinstance(inner, Mapping) else {}


def parsed(value: Any) -> Any:
    """Some models write an object as a text."""
    if isinstance(value, str) and value.lstrip()[:1] in ("{", "["):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _entries(value: Any) -> Iterator[tuple[str, Any]]:
    """Every name and value, however deep."""
    value = parsed(value)
    if isinstance(value, Mapping):
        for key, inner in value.items():
            yield str(key).lower(), inner
            yield from _entries(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _entries(inner)


def _decides(tool: str, args: Mapping[str, Any]) -> bool:
    entries = list(_entries(args))
    if tool == "create_doc":
        return any(
            key in STATE_FIELDS and str(value).strip().lower() not in NEW_STATES
            for key, value in entries
        )
    # Also as {"fieldname": "status", "value": ...}
    return any(
        key in STATE_FIELDS
        or (key in ("field", "fieldname") and str(value).lower() in STATE_FIELDS)
        for key, value in entries
    )


def kind_of_use(
    tool: str, hints: Mapping[str, Any] | None = None, args: Mapping[str, Any] | None = None
) -> Kind:
    """`hints` is what the server says about the tool. One that says nothing is a final step."""
    hints = hints or {}
    if tool == GATEWAY and (args or {}).get("action") == "help":
        return Kind.READ
    real, given = named(tool, args or {})
    if real in OURS:
        kind = OURS[real]
        if real in ("create_doc", "update_doc") and _decides(real, given):
            return Kind.FINAL
        return kind
    if tool == GATEWAY:  # an action that is newer than our list
        return Kind.FINAL
    if hints.get("readOnlyHint") is True:
        return Kind.READ
    return Kind.CHANGE if hints.get("destructiveHint") is False else Kind.FINAL


Rules = dict[str, dict[str, str]]  # connector -> kind -> choice


def level_from(chosen: Mapping[tuple[str, str], str], connector: str) -> Level:
    """What someone chose for a connector. A mix that is no level counts as the stricter one."""
    start = LEVELS[START]
    choices = {kind: _known(chosen.get((connector, str(kind)), start[kind])) for kind in start}
    if Sharing.OFF in choices.values():
        return Level.LOOK
    return Level.SOME if choices[Kind.CHANGE] is Sharing.ALLOW else Level.ASK


def rules_from(chosen: Mapping[tuple[str, str], str]) -> Rules:
    """All of someone's rules, with the start for what they never chose."""
    return {
        connector: {
            str(kind): str(choice)
            for kind, choice in LEVELS[level_from(chosen, connector)].items()
        }
        for connector in CONTROLLED
    }


def _known(choice: str) -> Sharing:
    return Sharing(choice) if choice in set(Sharing) else Sharing.OFF


def decide_use(
    who: Who, connector: str, kind: Kind, rules: Rules, by_playbook: bool = False
) -> Sharing:
    """Whether this use happens at once, waits for the owner's click, or not at all.

    A playbook gives no rights: whatever it leads to waits for a click.
    """
    if kind is Kind.READ:
        return Sharing.ALLOW  # what colleagues may read is decided before: policies/access.py
    if who is not Who.OWNER:
        return Sharing.OFF
    choice = _known(rules.get(connector, {}).get(str(kind), ""))
    return Sharing.ASK if choice is Sharing.ALLOW and by_playbook else choice
