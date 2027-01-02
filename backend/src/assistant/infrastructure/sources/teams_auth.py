"""Teams sign-in, driven by the backend. These tools are never given to the model."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable

from assistant.application.ports.arrivals import SignInEnded
from assistant.application.tracing import Tracer
from assistant.domain.errors import DomainError
from assistant.infrastructure.errors import explain
from assistant.infrastructure.sources.mcp import McpSources, UserMcpSources

POLL_SECONDS = 3
LOGIN_TIMEOUT = 900
CHECK_AFTER = 60  # seconds after a page was opened, when that work is done
CHECK_EVERY = 6 * 3600
_one_at_a_time = asyncio.Lock()  # for everyone together: each check starts a process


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
        self._ended = False  # Microsoft no longer accepts the saved sign-in
        self._next_check = 0.0
        self._check: asyncio.Task | None = None

    @property
    def login(self) -> dict:
        return self._login

    @login.setter
    def login(self, login: dict) -> None:
        self._login = login
        self._changed()

    async def connected(self) -> bool:
        """For showing it. Every page asks this when it opens, so it starts no process for it: that
        took half a second of a whole processor each time. Whether Microsoft still accepts the
        sign-in is looked up later, and now and then."""
        if not isinstance(self._mcp, UserMcpSources):
            return bool((await self.status()).get("signedIn"))  # the one on this computer
        if not await asyncio.to_thread(lambda: self._mcp.teams_signed_in):
            return False
        if time.monotonic() >= self._next_check and (self._check is None or self._check.done()):
            self._check = asyncio.create_task(self._check_later())
        return not self._ended

    async def _check_later(self) -> None:
        await asyncio.sleep(CHECK_AFTER)
        async with _one_at_a_time:
            self._next_check = time.monotonic() + CHECK_EVERY
            try:
                await self._mcp.teams_token()
                ended = False
            except SignInEnded:
                ended = True
            except Exception as error:  # says nothing about the sign-in
                logging.getLogger("assistant").info(
                    "A Teams sign-in was not checked: %s", type(error).__name__
                )
                return
        if ended != self._ended:
            self._ended = ended
            self.login = {"state": "idle", "url": "", "code": "", "detail": ""}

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
            if await self._sign_in(started):
                self._ended = False
                self._changed()  # only now is it stored, which is what the page shows
                if self._signed_in:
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
                self._fail("This code has expired. Please start again.")
        except Exception as error:
            self._tracer.event("connect", "teams", error)
            self._fail(explain(error))
        finally:
            if not started.done():
                started.set_result(None)
        return False

    def _fail(self, detail: str) -> None:
        self.login = {"state": "failed", "url": "", "code": "", "detail": detail}
