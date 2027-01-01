"""The one check before a model's tool call changes anything in Teams, the ERP or Gmail.

A model gets the tools of its user only through here. What the user's rules allow at once is
called; what needs their click is kept exactly as it is, on a card; the rest is refused.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from functools import partial, wraps
from typing import Any

from langchain_core.tools import BaseTool

from assistant.domain.entities.change import Change
from assistant.domain.policies.access import Sharing
from assistant.domain.policies.control import MAX_HELD, Kind, Rules, Who, decide_use, kind_of_use
from assistant.infrastructure.sources.changes import describe, read_back

NEVER = (
    "Not done. The user has switched this off on the page Connections. Tell them so, and do "
    "not try it in another way."
)
WAITS = (
    "Not done yet. It waits on a card below your answer until the user clicks there: {what}. Say "
    "that it waits for their click, never that it was done, and do not try it in another way."
)
Describe = Callable[[str, dict[str, Any], str], Awaitable[Change]]  # tool, arguments, kind
Check = Callable[[str, dict[str, Any], Any], Awaitable[Any]]  # tool, arguments, its reply
FINE = "Read back by the app: {text}"
NOT_FINE = (
    "Read back by the app: this is not certain. The ERP said yes, but {text} Tell the user exactly "
    "this, never say that it was done, and do not repeat the change."
)
UNCHECKED = " The chat, person or record could not be looked up, so say that they should check it."


async def _checked(tools: dict[str, BaseTool], name: str, args: dict[str, Any], reply: Any) -> Any:
    """The ERP's reply, with what the record shows afterwards. A model would take the reply alone
    for a proof."""
    pair = isinstance(reply, tuple)
    content = reply[0] if pair else reply
    parts = content if isinstance(content, list) else [content]
    said = "".join(p if isinstance(p, str) else p.get("text", "") for p in parts)
    try:
        body = json.loads(said)
    except ValueError:
        body = None
    if not isinstance(body, dict) or body.get("status") != "success":
        return reply  # it was refused, or it is not known what happened: the reply says so
    seen = await read_back(tools, name, args, body.get("data"))
    note = (FINE if seen.fine else NOT_FINE).format(text=seen.text)
    if isinstance(content, list):
        content = [*content, {"type": "text", "text": f"\n{note}"}]
    else:
        content = f"{content}\n{note}"
    return (content, reply[1]) if pair else content


class Gate:
    """For one specialist and one message. `held` collects what waits for the user's click."""

    def __init__(self, rules: Rules, by_playbook: bool = False) -> None:
        self._rules = rules
        self._by_playbook = by_playbook
        self._lock = asyncio.Lock()  # a model may call several tools at once
        self.held: list[Change] = []

    def guard(
        self, connector: str, tools: list[BaseTool], look_up: Describe | None = None
    ) -> list[BaseTool]:
        """`look_up` makes the card's text, for a connector that is no MCP server."""
        by_name = {tool.name: tool for tool in tools}
        look_up = look_up or partial(describe, by_name, connector)
        check = partial(_checked, by_name) if connector == "erp" else None
        return [
            tool
            if kind_of_use(tool.name, tool.metadata) is Kind.READ
            else self._guarded(connector, tool, look_up, check)
            for tool in tools
            if tool.name != "teams_login"  # begun here it could not be finished
        ]

    def _guarded(
        self, connector: str, tool: BaseTool, look_up: Describe, check: Check | None
    ) -> BaseTool:
        run = tool.coroutine
        pair = tool.response_format == "content_and_artifact"

        @wraps(run)
        async def call(**args: Any) -> Any:
            given = {name: value for name, value in args.items() if name != "runtime"}
            kind = kind_of_use(tool.name, tool.metadata, given)
            use = decide_use(Who.OWNER, connector, kind, self._rules, self._by_playbook)
            if use is Sharing.ALLOW:
                reply = await run(**args)
                return await check(tool.name, given, reply) if check else reply
            text = NEVER
            if use is Sharing.ASK:
                text = await self._hold(tool.name, given, kind, look_up)
            return (text, None) if pair else text

        return tool.model_copy(update={"coroutine": call})

    async def _hold(self, tool: str, args: dict, kind: Kind, look_up: Describe) -> str:
        async with self._lock:
            if len(self.held) >= MAX_HELD:
                return f"Not done: the card is full with {MAX_HELD}. Say what is left."
            try:
                change = await look_up(tool, args, str(kind))
            except Exception as error:
                return f"Not done, and not on the card. {error}"
            if change not in self.held:
                self.held.append(change)
        what = f"{change.title}, {change.place}" if change.place else change.title
        return WAITS.format(what=what) + ("" if change.checked else UNCHECKED)
