"""The team chart in the database, and the log of who changed it."""

from dataclasses import dataclass

import asyncpg

from assistant.domain.errors import DomainError
from assistant.domain.policies.team_chart import Chart, Place
from assistant.infrastructure.persistence.postgres import Postgres

# Everyone the ERP has confirmed. Someone who left is only listed while they are on the chart.
PEOPLE = (
    "select u.id::text, u.name, u.employee_id, u.active, coalesce(a.role, '') as title, "
    "c.role, coalesce(c.reports_to::text, '') as reports_to "
    "from app_users u left join org_chart c on c.user_id = u.id "
    "left join agents a on a.user_id = u.id "
    "where u.employee_id is not null and (u.active or c.user_id is not null) "
    "order by u.name, u.id"
)


@dataclass(frozen=True)
class Person:
    """Someone on the page: placed when there is a role."""

    id: str
    name: str
    employee_id: str
    title: str
    active: bool
    role: str
    reports_to: str


class PostgresOrgChart:
    def __init__(self, database: Postgres) -> None:
        self._database = database

    @property
    def configured(self) -> bool:
        return self._database.configured

    async def people(self) -> list[Person]:
        async with self._database.system_connection() as db:
            return await _people(db)

    async def chart(self) -> Chart:
        return _chart(await self.people())

    async def connections(self) -> dict[str, set[str]]:
        """The names of what each person has saved, by ID. Never what is in it."""
        async with self._database.system_connection() as db:
            rows = await db.fetch(
                "select user_id::text, array_agg(name) as names from connections group by user_id"
            )
        return {row["user_id"]: set(row["names"]) for row in rows}

    async def employees(self) -> dict[str, str]:
        return {p.employee_id: p.id for p in await self.people() if p.active}

    async def place(self, by: str, user_id: str, role: str, reports_to: str = "") -> None:
        async with self._database.system_connection() as db:
            people, chart = await self._locked(db)
            person = next((p for p in people if p.id == user_id), None)
            if person is None:
                raise DomainError("That person has not signed in here, or has left.")
            old = chart.places.get(user_id)
            new = chart.placed(Place(user_id, person.name, role, reports_to)).places[user_id]
            if old and (old.role, old.reports_to) == (role, reports_to):
                return
            await db.execute(
                "insert into org_chart (user_id, role, reports_to) values ($1, $2, $3) "
                "on conflict (user_id) do update set role = $2, reports_to = $3, "
                "changed_at = now()",
                user_id,
                role,
                reports_to or None,
            )
            await _log(db, by, user_id, old, new)

    async def remove(self, by: str, user_id: str) -> None:
        """Their team stays, with nobody above it."""
        async with self._database.system_connection() as db:
            _, chart = await self._locked(db)
            if old := chart.places.get(user_id):
                await db.execute("delete from org_chart where user_id = $1", user_id)
                await _log(db, by, user_id, old, None)

    @staticmethod
    async def _locked(db: asyncpg.Connection) -> tuple[list[Person], Chart]:
        """One change at a time, so that each is checked against the chart as it is."""
        await db.execute("lock table org_chart in share row exclusive mode")
        people = await _people(db)
        return people, _chart(people)


async def _people(db: asyncpg.Connection) -> list[Person]:
    return [Person(**{**row, "role": row["role"] or ""}) for row in await db.fetch(PEOPLE)]


def _chart(people: list[Person]) -> Chart:
    return Chart(
        {
            p.id: Place(p.id, p.name, p.role, p.reports_to, p.title, p.active)
            for p in people
            if p.role
        }
    )


async def _log(
    db: asyncpg.Connection, by: str, user_id: str, old: Place | None, new: Place | None
) -> None:
    await db.execute(
        "insert into org_changes (changed_by, user_id, old_role, old_reports_to, role, reports_to) "
        "values ($1, $2, $3, $4, $5, $6)",
        by,
        user_id,
        old and old.role,
        (old and old.reports_to) or None,
        new and new.role,
        (new and new.reports_to) or None,
    )
