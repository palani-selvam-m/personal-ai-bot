"""Asks other bots over A2A."""

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.client.client import Client, ClientCallContext
from a2a.types import a2a_pb2 as a2a
from a2a.utils.errors import A2AError, TaskNotFoundError

from assistant.application.ports.requests import Reply
from assistant.application.use_cases.orchestrator import request_id_of
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import MOST_TIME, RequestType
from assistant.infrastructure.a2a.messages import BINDING, as_reply, card, question
from assistant.infrastructure.a2a.passes import Passes

ADDRESS = "http://localhost/a2a"
TIMEOUT = MOST_TIME.total_seconds() + 10  # the other side gives up first, and says why


class A2ANetwork:
    """All bots live in this app for now, so the calls go to it directly and never leave it."""

    def __init__(self, passes: Passes) -> None:
        self._passes = passes
        self._http: httpx.AsyncClient | None = None

    def connect(self, app: Callable[..., Awaitable[Any]]) -> None:
        self._http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), timeout=TIMEOUT)

    async def close(self) -> None:
        if self._http:
            await self._http.aclose()

    async def ask(
        self, requester: str, bot_id: str, text: str, leg: str = "", wanted: str = ""
    ) -> Reply:
        message = question(text, str(uuid.uuid4()), wanted=wanted)
        return await self._send(requester, bot_id, message, leg)

    async def ask_owner(
        self,
        requester: str,
        bot_id: str,
        text: str,
        topics: list[RequestType],
        key: str,
        leg: str = "",
        wanted: str = "",
        until: datetime | None = None,
    ) -> Reply:
        message = question(text, key, topics, wanted, until)
        return await self._send(requester, bot_id, message, leg)

    async def withdraw(self, requester: str, bot_id: str, key: str) -> None:
        request = a2a.CancelTaskRequest(id=request_id_of(requester, key))
        try:
            await self._bot(bot_id).cancel_task(request, context=self._call(requester, bot_id))
        except TaskNotFoundError:
            pass  # it was never asked
        except A2AError as error:
            raise DomainError(str(error)) from error

    async def _send(self, requester: str, bot_id: str, message: a2a.Message, leg: str) -> Reply:
        request = a2a.SendMessageRequest(message=message)
        call = self._call(requester, bot_id, leg)
        try:
            async for part in self._bot(bot_id).send_message(request, context=call):
                if part.HasField("task"):
                    return as_reply(part.task)
        except A2AError as error:
            raise DomainError(str(error)) from error
        raise DomainError("The other assistant did not answer.")

    def _bot(self, bot_id: str) -> Client:
        if self._http is None:
            raise DomainError("The assistants are not connected yet.")
        config = ClientConfig(
            streaming=False, httpx_client=self._http, supported_protocol_bindings=[BINDING]
        )
        return ClientFactory(config).create(card(bot_id, ADDRESS))

    def _call(self, requester: str, bot_id: str, leg: str = "") -> ClientCallContext:
        """Every call gets a pass of its own."""
        given = self._passes.issue(requester, bot_id, leg)
        return ClientCallContext(
            service_parameters={"Authorization": f"Bearer {given}"}, timeout=TIMEOUT
        )
