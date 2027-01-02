"""What someone lets their bot do, and what it wanted to do and waits for their click."""

import json
from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta
from uuid import UUID

from assistant.application.ports.live import SILENT, LivePort
from assistant.domain.entities.action import Outcome
from assistant.domain.entities.change import Change
from assistant.domain.policies.actions import VALID_FOR
from assistant.infrastructure.persistence.actions import GIVE_UP, MAX_LISTED
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.security.knowledge_keys import Cipher

KEEP = timedelta(days=30)  # like chats: they hold messages and values
COLUMNS = (
    "id, connector, tool, kind, content, text, before, status, result, created_at, decided_at"
)
SEALED = ("args", "title", "place", "details", "checked")
STOPPED = (
    "The app was interrupted before the result was confirmed. Check before trying again."
)


class PostgresRules:
    def __init__(self, database: Postgres, user_id: str) -> None:
        self._database = database
        self._user_id = user_id

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def chosen(self) -> dict[tuple[str, str], str]:
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                "select connector, kind, choice from bot_rules where user_id = $1", self._user_id
            )
        return {(row["connector"], row["kind"]): row["choice"] for row in rows}

    async def choose(self, connector: str, choices: Mapping[str, str]) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.executemany(  # all or none
                "insert into bot_rules (user_id, connector, kind, choice) values ($1, $2, $3, $4) "
                "on conflict (user_id, connector, kind) do update set choice = excluded.choice",
                [(self._user_id, connector, kind, choice) for kind, choice in choices.items()],
            )


class PostgresChanges:
    """Every statement filters by user, the database checks that again, and the texts are
    encrypted with a key of this user alone."""

    def __init__(
        self, database: Postgres, user_id: str, cipher: Cipher, live: LivePort = SILENT
    ) -> None:
        self._database = database
        self._user_id = user_id
        self._cipher = cipher
        self._live = live

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def add(self, changes: list[Change]) -> list[Change]:
        async with self._database.connection(self._user_id) as db:
            added = [
                self._change(
                    await db.fetchrow(
                        "insert into changes (user_id, connector, tool, kind, content, text, "
                        f"before) values ($1, $2, $3, $4, $5, $6, $7) returning {COLUMNS}",
                        self._user_id,
                        c.connector,
                        c.tool,
                        c.kind,
                        self._cipher.seal(json.dumps({key: getattr(c, key) for key in SEALED})),
                        self._cipher.seal(c.text),
                        c.before,
                    )
                )
                for c in changes
            ]
        self._live.changed(self._user_id, "actions")
        return added

    async def recent(self) -> list[Change]:
        async with self._database.connection(self._user_id) as db:
            await self._tidy(db)
            rows = await db.fetch(
                f"select {COLUMNS} from changes where user_id = $1 order by position desc limit $2",
                self._user_id,
                MAX_LISTED,
            )
            chats = await db.fetch(
                "select unnest(m.changes) as change, m.conversation_id from messages m "
                "join conversations c on c.id = m.conversation_id "
                "where c.user_id = $1 and m.changes && $2::uuid[]",
                self._user_id,
                [row["id"] for row in rows],
            )
        chat_of = {str(row["change"]): str(row["conversation_id"]) for row in chats}
        return [
            replace(change, conversation_id=chat_of.get(change.id, ""))
            for change in map(self._change, rows)
        ]

    async def get(self, ids: list[str]) -> list[Change]:
        async with self._database.connection(self._user_id) as db:
            await self._tidy(db)
            rows = await db.fetch(
                f"select {COLUMNS} from changes where user_id = $1 and id = any($2::uuid[]) "
                "order by position",
                self._user_id,
                [UUID(i) for i in ids],
            )
        return [self._change(row) for row in rows]

    async def reword(self, change_id: str, text: str) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update changes set text = $3 "
                "where user_id = $1 and id = $2 and status = 'waiting' and text <> ''",
                self._user_id,
                UUID(change_id),
                self._cipher.seal(text),
            )
        self._live.changed(self._user_id, "actions")

    async def claim(self, ids: list[str]) -> list[Change]:
        async with self._database.connection(self._user_id) as db:
            await self._tidy(db)
            rows = await db.fetch(
                "update changes set status = 'running', decided_at = now() "
                "where user_id = $1 and id = any($2::uuid[]) and status = 'waiting' "
                f"returning {COLUMNS}, position",
                self._user_id,
                [UUID(i) for i in ids],
            )
        self._live.changed(self._user_id, "actions")
        return [self._change(row) for row in sorted(rows, key=lambda row: row["position"])]

    async def finish(self, change_id: str, outcome: Outcome) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update changes set status = $3, result = $4 "
                "where user_id = $1 and id = $2 and status = 'running'",
                self._user_id,
                UUID(change_id),
                outcome.status,
                self._cipher.seal(outcome.result),
            )
        self._live.changed(self._user_id, "actions")

    async def dismiss(self, ids: list[str]) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update changes set status = 'dismissed', decided_at = now() "
                "where user_id = $1 and id = any($2::uuid[]) and status = 'waiting'",
                self._user_id,
                [UUID(i) for i in ids],
            )
        self._live.changed(self._user_id, "actions")

    async def settle(self, ids: list[str], result: str) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update changes set status = 'done', result = $3 "
                "where user_id = $1 and id = any($2::uuid[]) and status = 'unknown'",
                self._user_id,
                [UUID(i) for i in ids],
                self._cipher.seal(result),
            )
        self._live.changed(self._user_id, "actions")

    async def reopen(self, ids: list[str]) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update changes set status = 'waiting', result = $3, decided_at = null, "
                "created_at = now() "
                "where user_id = $1 and id = any($2::uuid[]) and status in ('unknown', 'failed')",
                self._user_id,
                [UUID(i) for i in ids],
                self._cipher.seal(""),
            )
        self._live.changed(self._user_id, "actions")

    async def _tidy(self, db) -> None:
        await db.execute(
            "delete from changes where user_id = $1 and created_at < now() - $2::interval",
            self._user_id,
            KEEP,
        )
        await db.execute(
            "update changes set status = 'expired' "
            "where user_id = $1 and status = 'waiting' and created_at < now() - $2::interval",
            self._user_id,
            VALID_FOR,
        )
        await db.execute(
            "update changes set status = 'unknown', result = $3 "
            "where user_id = $1 and status = 'running' and decided_at < now() - $2::interval",
            self._user_id,
            GIVE_UP,
            self._cipher.seal(STOPPED),
        )

    def _change(self, row) -> Change:
        values = {k: v for k, v in dict(row).items() if k not in ("position", "content")}
        values |= json.loads(self._cipher.open(row["content"]))
        opened = {key: self._cipher.open(row[key]) for key in ("text", "result")}
        return Change(**{**values, **opened, "id": str(row["id"])})
