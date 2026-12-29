"""The PostgreSQL connection.

asyncpg rather than psycopg: psycopg's async mode cannot run on the Windows event loop that
starting the Teams process needs.
"""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg

from assistant.domain.errors import DomainError

MIGRATIONS = Path(__file__).with_name("migrations")
TIMEOUT = 5  # seconds
RETRY_AFTER = 30  # seconds before trying again, so an outage does not slow down every question
LOCAL = {"localhost", "127.0.0.1", "::1"}


class Postgres:
    def __init__(self, url: str) -> None:
        self._url = url
        self._pool: asyncpg.Pool | None = None
        self._lock = asyncio.Lock()
        self._failed: tuple[float, DomainError] | None = None

    @property
    def configured(self) -> bool:
        return bool(self._url)

    def require(self) -> None:
        if not self._url:
            raise DomainError("Set DATABASE_URL in .env to use memory.")

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[asyncpg.Connection]:
        """A connection in a transaction. Failures come out as readable DomainErrors."""
        self.require()
        try:
            pool = await self._open()
            async with pool.acquire(timeout=TIMEOUT) as connection, connection.transaction():
                yield connection
        except asyncpg.UndefinedTableError as error:
            raise DomainError(
                "The memory tables do not exist yet. "
                "Run: python -m assistant.interfaces.cli.migrate"
            ) from error
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError) as error:
            raise DomainError(f"The memory database could not be used: {_reason(error)}") from error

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
                    max_size=5,
                    timeout=TIMEOUT,
                    command_timeout=10,
                    # Supabase's transaction pooler does not support prepared statements.
                    statement_cache_size=0,
                    **_encryption(self._url),
                )
            except (asyncpg.PostgresError, OSError, TimeoutError, ValueError) as error:
                failure = DomainError(
                    f"The memory database could not be reached: {_reason(error)}"
                )
                self._failed = time.monotonic(), failure
                raise failure from error
            self._failed = None
            return self._pool

    async def migrate(self) -> list[str]:
        """Runs the migrations that have not run yet, all or none. Returns their names."""
        async with self.connection() as connection:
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


def _reason(error: Exception) -> str:
    # A malformed URL is quoted in its error, and it holds the password.
    if isinstance(error, ValueError):
        return "DATABASE_URL is not a valid PostgreSQL address"
    return str(error) or type(error).__name__
