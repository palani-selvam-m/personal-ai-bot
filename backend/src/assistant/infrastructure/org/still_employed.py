"""Asks the ERP from time to time whether someone who was confirmed is still an active employee."""

import asyncio
import logging
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from assistant.application.ports.identities import IdentityStore
from assistant.domain.entities.identity import Identity
from assistant.infrastructure.org.erp_identity import read_employee

EVERY = timedelta(days=1)
TRY_AGAIN = 600  # seconds, while the ERP is away
TIMEOUT = 20
log = logging.getLogger("assistant")


class StillEmployed:
    def __init__(
        self,
        store: IdentityStore,
        workspace: Callable[[str], Any],
        read: Callable = read_employee,
    ) -> None:
        self._store = store
        self._workspace = workspace
        self._read = read
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._away: dict[str, float] = {}  # when it can be tried again

    async def __call__(self, user: Identity, now: bool = False) -> Identity:
        """`now`: on signing in. While the ERP is away, whoever was confirmed stays confirmed."""
        if not self._due(user, now):
            return user
        async with self._locks[user.id]:
            user = await asyncio.to_thread(self._store.identity, user.id, now) or user
            if not self._due(user, now):  # done while this one waited
                return user
            return await self._check(user)

    def _due(self, user: Identity, now: bool) -> bool:
        if not user.ready:
            return False
        if now:
            return True
        fresh = user.checked_at and datetime.now(UTC) - user.checked_at < EVERY
        return not fresh and self._away.get(user.id, 0) < time.monotonic()

    async def _check(self, user: Identity) -> Identity:
        person = await asyncio.to_thread(self._workspace, user.id)
        try:
            async with asyncio.timeout(TIMEOUT):
                employee = await self._read(person.mcp)
        except Exception as error:
            ended = _refused(error) or not await asyncio.to_thread(_signed_in, person)
            if not ended:
                log.info("The ERP could not be asked: %s", type(error).__name__)
                self._away[user.id] = time.monotonic() + TRY_AGAIN
                return user
            active = True
        else:
            if employee and employee.active and employee.id == user.employee_id:
                return await asyncio.to_thread(self._store.confirm, user.id, employee, None)
            # Another employee's account says nothing about this one.
            active = bool(employee) and employee.id != user.employee_id
        await asyncio.to_thread(self._store.end, user.id, active=active)
        return await asyncio.to_thread(self._store.identity, user.id, True) or user


def _signed_in(person: Any) -> bool:
    return person.erp_oauth.signed_in(person.config.erp()["url"])


def _refused(error: BaseException) -> bool:
    if isinstance(error, BaseExceptionGroup):
        return any(_refused(e) for e in error.exceptions)
    return isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (401, 403)
