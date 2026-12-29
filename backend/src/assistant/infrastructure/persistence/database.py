"""Signed-in users and their connections, in one SQLite file.

Tokens are encrypted before they are written. The key stays in a file outside the database.
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from assistant.infrastructure.security.token_store import TokenStore

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    email TEXT PRIMARY KEY, provider TEXT NOT NULL,
    first_sign_in TEXT NOT NULL, last_sign_in TEXT NOT NULL,
    setup_done INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS connections (
    owner TEXT NOT NULL, name TEXT NOT NULL, account TEXT NOT NULL DEFAULT '',
    value TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (owner, name));
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path

    @contextmanager
    def connect(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self._path)
        try:
            with connection:  # commits, or rolls back on an error
                connection.executescript(SCHEMA)
                _upgrade(connection)
                yield connection
        finally:
            connection.close()

    def record_sign_in(self, email: str, provider: str) -> None:
        now = _now()
        with self.connect() as db:
            db.execute(
                "INSERT INTO users (email, provider, first_sign_in, last_sign_in) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(email) DO UPDATE "
                "SET provider = excluded.provider, last_sign_in = excluded.last_sign_in",
                (email, provider, now, now),
            )


    def setup_done(self, email: str) -> bool:
        with self.connect() as db:
            row = db.execute("SELECT setup_done FROM users WHERE email = ?", (email,)).fetchone()
        return bool(row and row[0])

    def finish_setup(self, email: str) -> None:
        now = _now()
        with self.connect() as db:
            # A session from before the users table has no row yet.
            db.execute(
                "INSERT INTO users VALUES (?, '', ?, ?, 1) "
                "ON CONFLICT(email) DO UPDATE SET setup_done = 1",
                (email, now, now),
            )


def _upgrade(db: sqlite3.Connection) -> None:
    """Adds what a database made by an earlier version lacks."""
    columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
    if "setup_done" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN setup_done INTEGER NOT NULL DEFAULT 0")


class DbTokenStore(TokenStore):
    """One owner's encrypted values as database rows. The owner "" is the app itself."""

    def __init__(self, database: Database, key_dir: Path, owner: str = "") -> None:
        super().__init__(key_dir)
        self._database = database
        self._owner = owner

    def save(self, name: str, value: dict) -> None:
        row = (self._owner, name, value.get("email", ""), self.seal(json.dumps(value)), _now())
        with self._database.connect() as db:
            db.execute("INSERT OR REPLACE INTO connections VALUES (?, ?, ?, ?, ?)", row)

    def load(self, name: str) -> dict | None:
        with self._database.connect() as db:
            row = db.execute(
                "SELECT value FROM connections WHERE owner = ? AND name = ?", (self._owner, name)
            ).fetchone()
        return json.loads(self._cipher().decrypt(row[0].encode())) if row else None

    def delete(self, name: str) -> None:
        with self._database.connect() as db:
            db.execute(
                "DELETE FROM connections WHERE owner = ? AND name = ?", (self._owner, name)
            )
