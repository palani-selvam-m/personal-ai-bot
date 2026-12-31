"""Sending to one-to-one chats in Teams, and reading what came back.

TeamsMessenger works from what the user confirmed on a card, and no model takes part. What the user
asks for in the chat is sent by the agent with the connector's own tools instead.
"""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool

from assistant.application.ports.jobs import ChatMessage, Refused
from assistant.domain.errors import DomainError
from assistant.infrastructure.sources.mcp import McpSources

SEND, READ = "teams_send_message", "teams_get_messages"
TIMEOUT = 60  # seconds for one call
PAUSE = 2  # seconds between messages, so that Teams does not take them for spam
MAX_READ = 200
# Answers after which the message certainly did not go out. Any other failure leaves that open.
CERTAIN = re.compile(r"failed \(4\d\d\)|limiting requests|not signed in|sign in again", re.I)


async def call(tools: dict[str, BaseTool], tool: str, /, **args):
    if tool not in tools:
        raise Refused(f"The Teams tool {tool} is not available.")
    request = {"type": "tool_call", "id": tool, "name": tool, "args": args}
    async with asyncio.timeout(TIMEOUT):
        reply: ToolMessage = await tools[tool].ainvoke(request)
    if reply.status == "error":
        reason = reply.text[:300] or "Teams gave no reason."
        raise (Refused if CERTAIN.search(reason) else DomainError)(reason)
    try:
        return json.loads(reply.text)
    except ValueError:
        raise DomainError(reply.text[:300] or "Teams sent an empty answer.") from None


class TeamsMessenger:
    def __init__(self, mcp: McpSources) -> None:
        self._mcp = mcp

    @asynccontextmanager
    async def open(self) -> AsyncIterator["TeamsChats"]:
        async with self._mcp.tools_for_actions("teams", {SEND, READ}) as found:
            yield TeamsChats({tool.name: tool for tool in found})


class TeamsChats:
    def __init__(self, tools: dict[str, BaseTool]) -> None:
        self._tools = tools
        self._sent = 0

    async def send(self, chat_id: str, text: str) -> None:
        if self._sent:
            await asyncio.sleep(PAUSE)
        self._sent += 1
        # Without mentionRecipient=False, a name in the text would become a mention, so the
        # message would differ from what the user confirmed.
        reply = await call(
            self._tools, SEND, conversationId=chat_id, text=text, mentionRecipient=False
        )
        if not isinstance(reply, dict) or not reply.get("sent"):
            raise DomainError("Teams did not say that it was sent.")

    async def messages(self, chat_id: str, since: datetime) -> list[ChatMessage]:
        found = await call(
            self._tools, READ, conversationId=chat_id, since=since.isoformat(), limit=MAX_READ
        )
        read = [
            ChatMessage(
                id=str(m["id"]),
                mine=bool(m["isMine"]),
                text=m["text"],
                at=datetime.fromisoformat(m["time"]),
            )
            for m in found
            if m.get("kind") != "call"
        ]
        return sorted(read, key=lambda m: m.at)
