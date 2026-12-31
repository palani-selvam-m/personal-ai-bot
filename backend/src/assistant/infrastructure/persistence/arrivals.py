import json
from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import UUID

from assistant.application.ports.arrivals import Begun, Due, News
from assistant.application.ports.live import SILENT, LivePort
from assistant.domain.entities.arrival import Arrival, Channel, Watch
from assistant.domain.policies.arrivals import KEEP, ONLY_IF_ASKED
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.security.knowledge_keys import Cipher

MAX_SHOWN = 50
SEALED = ("thread_id", "sender", "title", "preview", "link")


class PostgresArrivals:
    """New messages of one user. Every statement filters by user, the database checks that again,
    and what they say is encrypted with a key of this user alone."""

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

    def _changed(self) -> None:
        self._live.changed(self._user_id, "arrivals")

    async def recent(self) -> list[Arrival]:
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch(
                "select * from arrivals where user_id = $1 and created_at > now() - $2::interval "
                "order by at desc limit $3",
                self._user_id,
                KEEP,
                MAX_SHOWN,
            )
        return [
            Arrival(
                channel=row["channel"],
                external_id=row["external_id"],
                kind=row["kind"],
                at=row["at"],
                id=str(row["id"]),
                seen=row["seen_at"] is not None,
                **json.loads(self._cipher.open(row["content"])),
            )
            for row in rows
        ]

    async def unseen(self) -> int:
        async with self._database.connection(self._user_id) as db:
            return await db.fetchval(
                "select count(*) from arrivals where user_id = $1 and seen_at is null",
                self._user_id,
            )

    async def seen(self, ids: Sequence[str]) -> None:
        """These and all older ones, which may be too many for the list."""
        async with self._database.connection(self._user_id) as db:
            done = await db.execute(
                "update arrivals set seen_at = now() "
                "where user_id = $1 and seen_at is null and at <= (select max(at) from arrivals "
                "where user_id = $1 and id = any($2::uuid[]))",
                self._user_id,
                [UUID(i) for i in ids],
            )
        if done != "UPDATE 0":
            self._changed()

    async def watches(self) -> dict[Channel, Watch]:
        async with self._database.connection(self._user_id) as db:
            rows = await db.fetch("select * from watches where user_id = $1", self._user_id)
        return {
            row["channel"]: Watch(
                row["channel"],
                row["active"],
                row["cursor"],
                row["lookup"],
                row["renewed_at"],
                row["problem"],
                json.loads(self._cipher.open(row["details"]) or "{}"),
            )
            for row in rows
        }

    async def begun(self, channel: Channel, begun: Begun, afresh: bool) -> None:
        async with self._database.connection(self._user_id) as db:
            if afresh:  # what another account of theirs got is not of this one
                await db.execute(
                    "delete from arrivals where user_id = $1 and channel = $2 and exists (select 1 "
                    "from watches w where w.user_id = $1 and w.channel = $2 "
                    "and w.lookup not in ('', $3))",
                    self._user_id,
                    channel,
                    begun.lookup,
                )
            await db.execute(
                "insert into watches (user_id, channel, cursor, lookup, details, renewed_at) "
                "values ($1, $2, $3, $4, $5, now()) on conflict (user_id, channel) do update set "
                "cursor = case when $6 or watches.cursor = '' then excluded.cursor "
                "else watches.cursor end, "
                "lookup = excluded.lookup, details = excluded.details, renewed_at = now()",
                self._user_id,
                channel,
                begun.cursor,
                begun.lookup,
                self._cipher.seal(json.dumps(begun.details)) if begun.details else "",
                afresh,
            )

    async def keep(self, channel: Channel, news: News, look_again: timedelta) -> None:
        added = 0
        async with self._database.connection(self._user_id) as db:
            for item in news.arrivals:
                done = await db.execute(
                    "insert into arrivals (user_id, channel, external_id, kind, content, at) "
                    "values ($1, $2, $3, $4, $5, $6) on conflict do nothing",
                    self._user_id,
                    channel,
                    item.external_id,
                    item.kind,
                    self._cipher.seal(json.dumps({name: getattr(item, name) for name in SEALED})),
                    item.at,
                )
                added += done != "INSERT 0 0"
            repaired = await db.fetchval(
                "with before as (select problem from watches where user_id = $1 and channel = $2) "
                "update watches set cursor = $3, problem = '', next_at = now() + $4::interval "
                "where user_id = $1 and channel = $2 and active "
                "returning (select problem <> '' from before)",
                self._user_id,
                channel,
                news.cursor,
                look_again,
            )
        if added or repaired:
            self._changed()

    async def failed(self, channel: Channel, problem: str, try_again: timedelta) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "insert into watches (user_id, channel, problem, next_at) "
                "values ($1, $2, $3, now() + $4::interval) on conflict (user_id, channel) "
                "do update set problem = excluded.problem, next_at = excluded.next_at",
                self._user_id,
                channel,
                problem,
                try_again,
            )
        self._changed()

    async def turn(self, channel: Channel, on: bool) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "insert into watches (user_id, channel, active) values ($1, $2, $3) "
                "on conflict (user_id, channel) do update set active = excluded.active, "
                "cursor = '', problem = '', renewed_at = null, next_at = now()",
                self._user_id,
                channel,
                on,
            )
        self._changed()

    async def forget(self, channel: Channel) -> None:
        async with self._database.connection(self._user_id) as db:
            await db.execute(
                "delete from arrivals where user_id = $1 and channel = $2", self._user_id, channel
            )
            await db.execute(
                "delete from watches where user_id = $1 and channel = $2 and active",
                self._user_id,
                channel,
            )
        self._changed()


class PostgresArrivalRegistry:
    """Finds whose account a notification is about, and which accounts to look after. It sees
    everyone's rows, but nothing of what they say."""

    def __init__(self, database: Postgres) -> None:
        self._database = database

    async def users_of(self, channel: Channel, lookup: str) -> list[str]:
        if not lookup:
            return []
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select user_id from watches where channel = $1 and lookup = $2 and active",
                channel,
                lookup,
            )
        return [str(row["user_id"]) for row in rows]

    async def due(self, channels: Sequence[Channel], now: datetime) -> list[Due]:
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select c.user_id, c.name from connections c left join watches w "
                "on w.user_id = c.user_id and w.channel = c.name where c.name = any($1::text[]) "
                "and ((w.user_id is null and c.name <> all($3::text[])) "
                "or (w.active and w.next_at <= $2)) order by w.next_at",
                list(channels),
                now,
                list(ONLY_IF_ASKED),
            )
        return [Due(str(row["user_id"]), row["name"]) for row in rows]

    async def watching(self, channel: Channel) -> list[str]:
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select w.user_id from watches w join connections c "
                "on c.user_id = w.user_id and c.name = w.channel "
                "where w.channel = $1 and w.active and w.cursor <> '' and w.problem = ''",
                channel,
            )
        return [str(row["user_id"]) for row in rows]

    async def postpone(self, due: Due, by: timedelta) -> None:
        async with self._database.system_connection() as db:
            await db.execute(
                "update watches set next_at = now() + $3::interval "
                "where user_id = $1 and channel = $2",
                due.user_id,
                due.channel,
                by,
            )
