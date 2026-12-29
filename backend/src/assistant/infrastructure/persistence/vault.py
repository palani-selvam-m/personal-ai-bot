"""Identities and their connections in PostgreSQL. Values arrive here encrypted.

The sign-in libraries are synchronous and run in threads as well as in the event loop, so this has
an event loop and a small pool of its own. What was read is kept for a short time: one page or
answer looks at the same few values many times.
"""

import asyncio
import json
import threading
import time
from collections import defaultdict
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import asyncpg
from cryptography.fernet import InvalidToken

from assistant.domain.entities.identity import Employee, Identity, Login
from assistant.domain.errors import DomainError
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.security.token_store import TokenStore

FRESH = 30  # seconds; another server may have changed it since
APP = ""  # the owner of what everyone shares


class Vault:
    def __init__(self, url: str) -> None:
        self._postgres = Postgres(url, pool_size=2)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._starting = threading.Lock()
        self._read: dict[str, tuple[float, dict[str, str]]] = {}  # by owner
        self._people: dict[str, tuple[float, Identity]] = {}  # by ID
        self._locks: dict[str, threading.Lock] = defaultdict(threading.Lock)

    @property
    def configured(self) -> bool:
        return self._postgres.configured

    def rows(self, owner: str, fresh: bool = False) -> dict[str, str]:
        """Everything this owner has stored. The first call waits for the database."""
        with self._locks[owner]:
            read_at, rows = self._read.get(owner, (0.0, None))
            if rows is not None and not fresh and time.monotonic() - read_at < FRESH:
                return rows
            try:
                rows = self._wait(self._fetch(owner))
            except DomainError:
                if rows is None or fresh:
                    raise
                # A short outage: what was read before is most likely still right.
            self._read[owner] = time.monotonic(), rows
            return rows

    def save(self, owner: str, name: str, value: str) -> None:
        with self._locks[owner]:
            self._wait(self._save(owner, name, value))
            self._read.pop(owner, None)

    def delete(self, owner: str, name: str) -> None:
        with self._locks[owner]:
            self._wait(self._delete(owner, name))
            self._read.pop(owner, None)

    # Identities. See ConfirmIdentity, which decides; this only reads and writes.

    def identity(self, user_id: str, fresh: bool = False) -> Identity | None:
        read_at, found = self._people.get(user_id, (0.0, None))
        if found and not fresh and time.monotonic() - read_at < FRESH:
            return found
        try:
            known = self._wait(self._find("u.id = $1", user_id))
        except DomainError:
            if found is None or fresh:
                raise
            known = found  # a short outage
        if known:
            self._people[user_id] = time.monotonic(), known
        else:
            self._people.pop(user_id, None)
        return known

    def opened_by(self, login: Login) -> Identity | None:
        return self._wait(
            self._find(
                "u.id = (select user_id from logins where provider = $1 and subject = $2)",
                login.provider,
                login.subject,
            )
        )

    def of_employee(self, employee: Employee) -> Identity | None:
        return self._wait(self._find("u.employee_id = $1", employee.id))

    def of_erp_user(self, email: str) -> Identity | None:
        return self._wait(self._find("u.erp_user = $1", email))

    def from_before(self, login: Login) -> Identity | None:
        return self._wait(self._find("u.employee_id is null and u.email = $1", login.email))

    def confirm(self, user_id: str, employee: Employee, login: Login | None) -> Identity:
        user_id = self._wait(self._confirm(user_id, employee, login))
        return self.identity(user_id, fresh=True)

    def signed_in(self, user_id: str, login: Login) -> None:
        self._wait(self._signed_in(user_id, login))

    def end(self, user_id: str, *, active: bool) -> None:
        self._change(
            user_id, "active = $2, confirm_again = true, checked_at = now()", active
        )

    def logins(self, user_id: str) -> list[str]:
        return self._wait(self._logins(user_id))

    def finish_setup(self, user_id: str) -> None:
        self._change(user_id, "setup_done = true")

    def _change(self, user_id: str, what: str, *values: Any) -> None:
        self._wait(self._execute(f"update app_users set {what} where id = $1", user_id, *values))
        self._people.pop(user_id, None)

    def close(self) -> None:
        if self._loop:
            self._wait(self._postgres.close())
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._loop = None

    def _wait(self, work: Coroutine[Any, Any, Any]) -> Any:
        with self._starting:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                threading.Thread(target=self._loop.run_forever, name="vault", daemon=True).start()
        return asyncio.run_coroutine_threadsafe(work, self._loop).result()

    async def _execute(self, statement: str, *values: Any) -> None:
        async with self._postgres.system_connection() as db:
            await db.execute(statement, *values)

    async def _find(self, condition: str, *values: Any) -> Identity | None:
        async with self._postgres.system_connection() as db:
            row = await db.fetchrow(f"select u.* from app_users u where {condition}", *values)
        return _identity(row) if row else None

    async def _confirm(self, user_id: str, employee: Employee, login: Login | None) -> str:
        said = (employee.id, employee.email, employee.name)
        async with self._postgres.system_connection() as db:
            if user_id:
                # The address was only there to find users from before. It has done its work.
                await db.execute(
                    "update app_users set employee_id = $2, erp_user = $3, name = $4, "
                    "email = null, active = true, confirm_again = false, checked_at = now() "
                    "where id = $1",
                    user_id,
                    *said,
                )
            else:
                user_id = await db.fetchval(
                    "insert into app_users (employee_id, erp_user, name, checked_at) "
                    "values ($1, $2, $3, now()) returning id",
                    *said,
                )
            if login:
                await _record(db, str(user_id), login)
        return str(user_id)

    async def _signed_in(self, user_id: str, login: Login) -> None:
        async with self._postgres.system_connection() as db:
            await _record(db, user_id, login)

    async def _logins(self, user_id: str) -> list[str]:
        async with self._postgres.system_connection() as db:
            rows = await db.fetch(
                "select email from logins where user_id = $1 order by first_sign_in", user_id
            )
        return list(dict.fromkeys(row["email"] for row in rows))

    async def _fetch(self, owner: str) -> dict[str, str]:
        async with self._postgres.system_connection() as db:
            if owner == APP:
                rows = await db.fetch("select name, value from app_connections")
            else:
                rows = await db.fetch(
                    "select name, value from connections where user_id = $1", owner
                )
        return {row["name"]: row["value"] for row in rows}

    async def _save(self, owner: str, name: str, value: str) -> None:
        async with self._postgres.system_connection() as db:
            await write(db, owner, name, value)

    async def _delete(self, owner: str, name: str) -> None:
        if owner == APP:
            await self._execute("delete from app_connections where name = $1", name)
        else:
            await self._execute(
                "delete from connections where user_id = $1 and name = $2", owner, name
            )


async def write(db: asyncpg.Connection, owner: str, name: str, value: str) -> None:
    changed = "do update set value = excluded.value, updated_at = now()"
    if owner == APP:
        await db.execute(
            "insert into app_connections (name, value) values ($1, $2) "
            f"on conflict (name) {changed}",
            name,
            value,
        )
        return
    await db.execute(
        "insert into connections (user_id, name, value) values ($1, $2, $3) "
        f"on conflict (user_id, name) {changed}",
        owner,
        name,
        value,
    )


async def _record(db: asyncpg.Connection, user_id: str, login: Login) -> None:
    await db.execute(
        "insert into logins (provider, subject, email, user_id) values ($1, $2, $3, $4) "
        "on conflict (provider, subject) do update "
        "set email = excluded.email, last_sign_in = now()",
        login.provider,
        login.subject,
        login.email,
        user_id,
    )
    await db.execute("update app_users set last_sign_in = now() where id = $1", user_id)


def _identity(row: asyncpg.Record) -> Identity:
    return Identity(
        id=str(row["id"]),
        employee_id=row["employee_id"] or "",
        email=row["erp_user"] or "",
        name=row["name"],
        active=row["active"],
        confirm_again=row["confirm_again"],
        checked_at=row["checked_at"],
        setup_done=row["setup_done"],
    )


class VaultTokenStore(TokenStore):
    """One owner's connections in the database, encrypted here."""

    def __init__(self, vault: Vault, key_dir: Path, key: str = "", owner: str = APP) -> None:
        super().__init__(key_dir, key)
        self._vault = vault
        self._owner = owner

    def save(self, name: str, value: dict) -> None:
        self._vault.save(self._owner, name, self.seal(json.dumps(value)))

    def load(self, name: str, fresh: bool = False) -> dict | None:
        sealed = self._vault.rows(self._owner, fresh).get(name)
        if sealed is None:
            return None
        try:
            return self.open(sealed)
        except InvalidToken as error:
            raise DomainError(
                "The saved connections were encrypted with another key. "
                "Set ENCRYPTION_KEY in .env to the key they were saved with."
            ) from error

    def delete(self, name: str) -> None:
        self._vault.delete(self._owner, name)
