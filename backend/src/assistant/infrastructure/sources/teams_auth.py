"""Teams sign-in, driven by the backend. These tools are never given to the model."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable

from assistant.application.tracing import Tracer
from assistant.domain.errors import DomainError
from assistant.infrastructure.errors import explain
from assistant.infrastructure.sources.mcp import McpSources

POLL_SECONDS = 3
LOGIN_TIMEOUT = 900


async def _call(session, name: str) -> dict:
    result = await session.call_tool(name, {})
    text = "".join(getattr(part, "text", "") for part in result.content)
    if result.isError:
        raise DomainError(f"Teams {name} failed: {text}")
    return json.loads(text)


class TeamsAuth:
    def __init__(
        self,
        mcp: McpSources,
        tracer: Tracer | None = None,
        changed: Callable[[], None] = lambda: None,  # tells the user's open pages
        signed_in: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._signed_in = signed_in  # called once a sign-in is complete and stored
        self._changed = changed
        self._mcp = mcp
        self._tracer = tracer or Tracer()
        self._task: asyncio.Task | None = None
        self._login = {"state": "idle", "url": "", "code": "", "detail": ""}

    @property
    def login(self) -> dict:
        return self._login

    @login.setter
    def login(self, login: dict) -> None:
        self._login = login
        self._changed()

    async def status(self) -> dict:
        async with self._mcp.session("teams") as session:
            return await _call(session, "teams_status")

    async def logout(self) -> None:
        if self._task:
            self._task.cancel()
        async with self._mcp.session("teams") as session:
            await _call(session, "teams_logout")
        self.login = {"state": "idle", "url": "", "code": "", "detail": ""}

    async def start_login(self) -> dict:
        if "teams" not in self._mcp.configured:
            raise DomainError("The Teams MCP is not installed. See README.")
        if self._task and not self._task.done():
            return self.login
        started = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._run(started))
        await started
        if self.login["state"] == "failed":
            raise DomainError(self.login["detail"])
        return self.login

    async def _run(self, started: asyncio.Future) -> None:
        # The MCP finishes the sign-in in the background of its own process,
        # so the same session stays open until it reports success.
        try:
            if await self._sign_in(started) and self._signed_in:
                await self._signed_in()
        except Exception as error:
            logging.getLogger("assistant").warning(
                "After the Teams sign-in: %s", type(error).__name__
            )

    async def _sign_in(self, started: asyncio.Future) -> bool:
        try:
            async with self._mcp.session("teams") as session:
                reply = await _call(session, "teams_login")
                if reply.get("alreadySignedIn"):
                    self.login = {"state": "connected", "url": "", "code": "", "detail": ""}
                    return True
                self.login = {
                    "state": "pending",
                    "url": reply["verificationUrl"],
                    "code": reply["userCode"],
                    "detail": "",
                }
                started.set_result(None)
                deadline = time.monotonic() + LOGIN_TIMEOUT
                while time.monotonic() < deadline:
                    await asyncio.sleep(POLL_SECONDS)
                    if (await _call(session, "teams_status")).get("signedIn"):
                        self._tracer.event("connect", "teams")
                        self.login = {"state": "connected", "url": "", "code": "", "detail": ""}
                        return True
                self._tracer.event("connect", "teams", TimeoutError())
                self._fail("The code expired. Start again.")
        except Exception as error:
            self._tracer.event("connect", "teams", error)
            self._fail(explain(error))
        finally:
            if not started.done():
                started.set_result(None)
        return False

    def _fail(self, detail: str) -> None:
        self.login = {"state": "failed", "url": "", "code": "", "detail": detail}
