from dataclasses import replace
from datetime import timedelta
from uuid import UUID

from assistant.application.ports.live import SILENT, LivePort
from assistant.domain.entities.action import Action, Outcome
from assistant.domain.policies.actions import VALID_FOR
from assistant.infrastructure.persistence.postgres import Postgres

MAX_LISTED = 50
GIVE_UP = timedelta(minutes=15)  # far longer than a full card takes
WRITTEN = (
    "doctype",
    "record",
    "decision",
    "title",
    "person",
    "from_state",
    "to_state",
    "modified",
    "reason",
    "needs_attention",
)
COLUMNS = ", ".join(("id", *WRITTEN, "status", "result", "created_at", "decided_at"))


class PostgresActions:
    """Every statement filters by user, and the database checks that again."""

    def __init__(self, database: Postgres, user_id: str, live: LivePort = SILENT) -> None:
        self._database = database
        self._user_id = user_id
        self._live = live

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def add(self, actions: list[Action]) -> list[Action]:
        places = ", ".join(f"${i}" for i in range(2, len(WRITTEN) + 2))
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update actions set status = 'dismissed', decided_at = now(), "
                "result = 'Replaced by a newer suggestion.' "
                "where user_id = $1 and status = 'waiting' and (doctype, record) in "
                "(select * from unnest($2::text[], $3::text[]))",
                self._user_id,
                [a.doctype for a in actions],
                [a.record for a in actions],
            )
            added = [
                _action(
                    await db.fetchrow(
                        f"insert into actions (user_id, {', '.join(WRITTEN)}) "
                        f"values ($1, {places}) returning {COLUMNS}",
                        self._user_id,
                        *(getattr(action, column) for column in WRITTEN),
                    )
                )
                for action in actions
            ]
        self._live.changed(self._user_id, "actions")
        return added

    async def recent(self) -> list[Action]:
        async with self._database.connection(self._user_id) as db:
            await self._tidy(db)
            rows = await db.fetch(
                f"select {COLUMNS} from actions where user_id = $1 order by position desc limit $2",
                self._user_id,
                MAX_LISTED,
            )
            chats = await db.fetch(
                "select unnest(m.actions) as action, m.conversation_id from messages m "
                "join conversations c on c.id = m.conversation_id "
                "where c.user_id = $1 and m.actions && $2::uuid[]",
                self._user_id,
                [row["id"] for row in rows],
            )
        chat_of = {str(row["action"]): str(row["conversation_id"]) for row in chats}
        return [
            replace(action, conversation_id=chat_of.get(action.id, ""))
            for action in map(_action, rows)
        ]

    async def get(self, ids: list[str]) -> list[Action]:
        async with self._database.connection(self._user_id) as db:
            await self._tidy(db)
            rows = await db.fetch(
                f"select {COLUMNS} from actions where user_id = $1 and id = any($2::uuid[]) "
                "order by position",
                self._user_id,
                [UUID(i) for i in ids],
            )
        return [_action(row) for row in rows]

    async def claim(self, ids: list[str]) -> list[Action]:
        async with self._database.connection(self._user_id) as db:
            await self._tidy(db)
            rows = await db.fetch(
                "update actions set status = 'running', decided_at = now() "
                "where user_id = $1 and id = any($2::uuid[]) and status = 'waiting' "
                f"returning {COLUMNS}, position",
                self._user_id,
                [UUID(i) for i in ids],
            )
        self._live.changed(self._user_id, "actions")
        return [_action(row) for row in sorted(rows, key=lambda row: row["position"])]

    async def finish(self, action_id: str, outcome: Outcome) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update actions set status = $3, result = $4 "
                "where user_id = $1 and id = $2 and status = 'running'",
                self._user_id,
                UUID(action_id),
                outcome.status,
                outcome.result,
            )
        self._live.changed(self._user_id, "actions")

    async def dismiss(self, ids: list[str]) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update actions set status = 'dismissed', decided_at = now() "
                "where user_id = $1 and id = any($2::uuid[]) and status = 'waiting'",
                self._user_id,
                [UUID(i) for i in ids],
            )
        self._live.changed(self._user_id, "actions")

    async def settle(self, ids: list[str], result: str) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update actions set status = 'done', result = $3 "
                "where user_id = $1 and id = any($2::uuid[]) and status = 'unknown'",
                self._user_id,
                [UUID(i) for i in ids],
                result,
            )
        self._live.changed(self._user_id, "actions")

    async def reopen(self, ids: list[str]) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "update actions set status = 'waiting', result = '', decided_at = null, "
                "created_at = now() "
                "where user_id = $1 and id = any($2::uuid[]) and status in ('unknown', 'failed')",
                self._user_id,
                [UUID(i) for i in ids],
            )
        self._live.changed(self._user_id, "actions")

    async def _tidy(self, db) -> None:
        await db.execute(
            "update actions set status = 'expired' "
            "where user_id = $1 and status = 'waiting' and created_at < now() - $2::interval",
            self._user_id,
            VALID_FOR,
        )
        await db.execute(
            "update actions set status = 'unknown', "
            "result = 'The app stopped before it knew the result. Check this record in the ERP.' "
            "where user_id = $1 and status = 'running' and decided_at < now() - $2::interval",
            self._user_id,
            GIVE_UP,
        )


def _action(row) -> Action:
    values = {key: value for key, value in dict(row).items() if key != "position"}
    return Action(**{**values, "id": str(row["id"])})
