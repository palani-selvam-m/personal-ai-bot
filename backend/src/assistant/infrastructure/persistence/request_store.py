"""Sharing choices, waiting requests and the log, in the same database as sign-in."""

from datetime import UTC, datetime

from assistant.domain.policies.access import RequestType, Sharing
from assistant.infrastructure.persistence.database import Database

SCHEMA = [
    "CREATE TABLE IF NOT EXISTS sharing "
    "(owner TEXT, request TEXT, choice TEXT, PRIMARY KEY (owner, request))",
    "CREATE TABLE IF NOT EXISTS bot_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, "
    "at TEXT, requester TEXT, owner TEXT, request TEXT, status TEXT)",
    "CREATE TABLE IF NOT EXISTS access_log "
    "(at TEXT, requester TEXT, owner TEXT, request TEXT, outcome TEXT)",
]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SqliteRequestStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def _run(self, query: str, *values) -> tuple[list[dict], int, int]:
        """Returns the rows, the number changed and the new row's id."""
        with self._database.connect() as db:
            for table in SCHEMA:
                db.execute(table)
            cursor = db.execute(query, values)
            names = [column[0] for column in cursor.description or []]
            rows = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
            return rows, cursor.rowcount, cursor.lastrowid

    def sharing(self, owner: str) -> dict[RequestType, Sharing]:
        rows = self._run("SELECT request, choice FROM sharing WHERE owner = ?", owner)[0]
        return {RequestType(row["request"]): Sharing(row["choice"]) for row in rows}

    def save_sharing(self, owner: str, request: RequestType, choice: Sharing) -> None:
        self._run("INSERT OR REPLACE INTO sharing VALUES (?, ?, ?)", owner, request, choice)

    def create_pending(self, requester: str, owner: str, request: RequestType) -> int:
        query = (
            "INSERT INTO bot_requests (at, requester, owner, request, status) "
            "VALUES (?, ?, ?, ?, 'pending')"
        )
        return self._run(query, _now(), requester, owner, request)[2]

    def get(self, request_id: int) -> dict | None:
        rows = self._run("SELECT * FROM bot_requests WHERE id = ?", request_id)[0]
        return rows[0] if rows else None

    def move(self, request_id: int, before: str, after: str) -> bool:
        query = "UPDATE bot_requests SET status = ? WHERE id = ? AND status = ?"
        return self._run(query, after, request_id, before)[1] == 1

    def pending_for(self, owner: str) -> list[dict]:
        query = "SELECT * FROM bot_requests WHERE owner = ? AND status = 'pending' ORDER BY id"
        return self._run(query, owner)[0]

    def record(self, requester: str, owner: str, request: str, outcome: str) -> None:
        query = "INSERT INTO access_log VALUES (?, ?, ?, ?, ?)"
        self._run(query, _now(), requester, owner, request, outcome)

    def log_about(self, owner: str, limit: int = 30) -> list[dict]:
        query = "SELECT * FROM access_log WHERE owner = ? ORDER BY rowid DESC LIMIT ?"
        return self._run(query, owner, limit)[0]
