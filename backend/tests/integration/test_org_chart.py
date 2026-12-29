"""The team chart in a real database. See test_persistence.py."""

import asyncio

import pytest

from assistant.domain.errors import DomainError
from assistant.domain.policies.access import Relation
from assistant.infrastructure.persistence.org_chart import PostgresOrgChart
from tests.integration.test_persistence import ID, needs_server, with_database

KARTHIK, ASHA, RAVI, ELI, DEV = (ID[n] for n in ("karthik", "asha", "ravi", "eli", "dev"))


async def changes(database):
    async with database.system_connection() as db:
        rows = await db.fetch("select * from org_changes order by id")
    fields = ("changed_by", "user_id", "old_role", "old_reports_to", "role", "reports_to")
    return [tuple(r[f] and str(r[f]) for f in fields) for r in rows]


@needs_server
def test_places_are_kept_changed_and_logged():
    async def test(database):
        org = PostgresOrgChart(database)
        assert {(p.name, p.role) for p in await org.people()} == {(n.title(), "") for n in ID}
        await org.place(ELI, KARTHIK, "pm")
        await org.place(ELI, ASHA, "tl", KARTHIK)
        await org.place(ELI, RAVI, "tl", KARTHIK)
        await org.place(ELI, DEV, "employee", ASHA)
        await org.place(ELI, DEV, "employee", ASHA)  # nothing new, so not logged

        chart = await PostgresOrgChart(database).chart()
        assert chart.relation(KARTHIK, DEV) is Relation.ABOVE
        assert chart.relation(RAVI, DEV) is None
        await org.place(ELI, DEV, "employee", RAVI)
        chart = await org.chart()
        assert (chart.relation(ASHA, DEV), chart.relation(RAVI, DEV)) == (None, Relation.ABOVE)

        await org.remove(KARTHIK, RAVI)
        await org.remove(KARTHIK, RAVI)  # already gone
        chart = await org.chart()
        assert RAVI not in chart.places and chart.places[DEV].reports_to == ""
        assert (await changes(database))[3:] == [
            (ELI, DEV, None, None, "employee", ASHA),
            (ELI, DEV, "employee", ASHA, "employee", RAVI),
            (KARTHIK, RAVI, "tl", KARTHIK, None, None),
        ]

    with_database(test)


@needs_server
def test_nothing_is_saved_when_it_is_refused():
    async def test(database):
        org = PostgresOrgChart(database)
        await org.place(ELI, ASHA, "tl")
        await org.place(ELI, DEV, "employee", ASHA)
        async with database.system_connection() as db:
            await db.execute("insert into app_users (id) values (gen_random_uuid())")
            new = await db.fetchval(
                "select id::text from app_users where employee_id is null order by email limit 1"
            )
            await db.execute("update app_users set active = false where id = $1", RAVI)
        before = await org.chart(), await changes(database)
        for person, role, leader in (
            (ASHA, "tl", DEV),
            (ASHA, "employee", ""),
            (new, "tl", ""),  # not confirmed by the ERP
            (RAVI, "tl", ""),  # left
            (ID["asha"][:-4] + "0000", "tl", ""),
        ):
            with pytest.raises(DomainError):
                await org.place(ELI, person, role, leader)
        assert (await org.chart(), await changes(database)) == before
        assert {p.id for p in await org.people()} == {KARTHIK, ASHA, ELI, DEV}

    with_database(test)


@needs_server
def test_someone_who_left_stays_visible_while_they_are_on_the_chart():
    async def test(database):
        org = PostgresOrgChart(database)
        await org.place(ELI, KARTHIK, "pm")
        await org.place(ELI, ASHA, "tl", KARTHIK)
        await org.place(ELI, DEV, "employee", ASHA)
        async with database.system_connection() as db:
            await db.execute("update app_users set active = false where id = $1", ASHA)
        chart = await org.chart()
        assert chart.places[ASHA].active is False
        assert (chart.relation(KARTHIK, DEV), chart.relation(ASHA, DEV)) == (Relation.ABOVE, None)

    with_database(test)


@needs_server
def test_changes_at_the_same_time_are_all_kept_and_checked():
    async def test(database):
        org = PostgresOrgChart(database)
        await org.place(ELI, KARTHIK, "pm")
        await asyncio.gather(
            *(org.place(ELI, who, "tl", KARTHIK) for who in (ASHA, RAVI, ELI, DEV))
        )
        assert {p.user_id for p in (await org.chart()).below(KARTHIK)} == {ASHA, RAVI, ELI, DEV}
        # Each is fine alone, but not both.
        both = await asyncio.gather(
            org.place(ELI, ASHA, "employee", RAVI),
            org.place(ELI, RAVI, "employee", KARTHIK),
            return_exceptions=True,
        )
        assert sum(isinstance(r, DomainError) for r in both) == 1

    with_database(test)
