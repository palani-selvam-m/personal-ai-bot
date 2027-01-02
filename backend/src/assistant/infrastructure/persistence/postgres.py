"""The PostgreSQL connection.

asyncpg rather than psycopg: psycopg's async mode cannot run on the Windows event loop that
starting the Teams process needs.
"""

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg

from assistant.domain.errors import DomainError

MIGRATIONS = Path(__file__).with_name("migrations")
TIMEOUT = 5  # seconds
ROLE = "tl_app"  # see 006_identity.sql
RETRY_AFTER = 30  # seconds before trying again, so an outage does not slow down every question
LOCAL = {"localhost", "127.0.0.1", "::1"}

Step = Callable[[asyncpg.Connection], Awaitable[None]]


class Postgres:
    def __init__(self, url: str, pool_size: int = 5) -> None:
        self._url = url
        self._pool_size = pool_size
        self._pool: asyncpg.Pool | None = None
        self._lock = asyncio.Lock()
        self._failed: tuple[float, DomainError] | None = None

    @property
    def configured(self) -> bool:
        return bool(self._url)

    def require(self) -> None:
        if not self._url:
            raise DomainError("Set DATABASE_URL in .env to use this.")

    @asynccontextmanager
    async def connection(self, user_id: str) -> AsyncIterator[asyncpg.Connection]:
        """For one person's own data. The database itself gives and takes only their rows,
        whatever the statement says."""
        if not user_id:
            raise DomainError("It is not known whose data this is.")
        async with self.system_connection() as connection:
            await connection.execute(
                "select set_config('role', $1, true), set_config('app.user_id', $2, true)",
                ROLE,
                user_id,
            )
            try:
                yield connection
            except asyncpg.InsufficientPrivilegeError as error:
                raise DomainError("That is not yours, so it cannot be used.") from error

    @asynccontextmanager
    async def system_connection(self) -> AsyncIterator[asyncpg.Connection]:
        """Reaches everyone's rows. Only for sign-in, connections, the follow-up timer, the
        orchestrator and migrations: tests/unit/test_locks.py holds the list.

        In a transaction. Failures come out as readable DomainErrors.
        """
        self.require()
        try:
            pool = await self._open()
            async with pool.acquire(timeout=TIMEOUT) as connection, connection.transaction():
                yield connection
        except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError) as error:
            raise DomainError(
                "The database tables are missing or out of date. "
                "Run: python -m assistant.interfaces.cli.migrate"
            ) from error
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError) as error:
            raise DomainError(_unusable(error)) from error

    async def _open(self) -> asyncpg.Pool:
        async with self._lock:
            if self._pool:
                return self._pool
            if self._failed and time.monotonic() - self._failed[0] < RETRY_AFTER:
                raise self._failed[1]
            try:
                self._pool = await asyncpg.create_pool(
                    self._url,
                    min_size=1,
                    max_size=self._pool_size,
                    timeout=TIMEOUT,
                    command_timeout=10,
                    # Supabase's transaction pooler does not support prepared statements.
                    statement_cache_size=0,
                    **_encryption(self._url),
                )
            except (asyncpg.PostgresError, OSError, TimeoutError, ValueError) as error:
                failure = DomainError(_unusable(error))
                self._failed = time.monotonic(), failure
                raise failure from error
            self._failed = None
            return self._pool

    async def migrate(self, then: Mapping[str, Step] | None = None) -> list[str]:
        """Runs the migrations that have not run yet, all or none. Returns their names.

        `then` has what must follow a migration and cannot be done in SQL, by its name.
        """
        async with self.system_connection() as connection:
            await connection.execute(
                "create table if not exists schema_migrations (name text primary key);"
                "alter table schema_migrations enable row level security;"
            )
            rows = await connection.fetch("select name from schema_migrations")
            done = {row["name"] for row in rows}
            new = [f for f in sorted(MIGRATIONS.glob("*.sql")) if f.name not in done]
            for file in new:
                await connection.execute(file.read_text(encoding="utf-8"))
                await connection.execute(
                    "insert into schema_migrations (name) values ($1)", file.name
                )
                if then and file.name in then:
                    await then[file.name](connection)
        return [file.name for file in new]

    async def close(self) -> None:
        if self._pool:
            await self._pool.close()
            self._pool = None


def _encryption(url: str) -> dict:
    """Anything but a database on this computer must be encrypted, unless the URL decides."""
    if "sslmode=" in url or urlsplit(url).hostname in LOCAL:
        return {}
    return {"ssl": "require"}


def _unusable(error: Exception) -> str:
    return f"Couldn't connect to the database. Please try again. ({_reason(error)})"


def _reason(error: Exception) -> str:
    # A malformed URL is quoted in its error, and it holds the password.
    if isinstance(error, ValueError):
        return "DATABASE_URL is not a valid PostgreSQL address"
    return str(error) or type(error).__name__
