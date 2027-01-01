"""New messages and watches in a real database. Server: see test_persistence.py."""

import asyncio
from datetime import UTC, datetime, timedelta

from assistant.application.ports.arrivals import Begun, Due, News
from assistant.domain.entities.arrival import Arrival
from assistant.infrastructure.persistence.arrivals import (
    PostgresArrivalRegistry,
    PostgresArrivals,
)
from tests.integration.test_cleanup import Told
from tests.integration.test_persistence import ID, KEYS, needs_server, with_database

A, B = ID["asha"], ID["ravi"]
NOW = datetime.now(UTC)
SOON, LATER = timedelta(seconds=-1), timedelta(minutes=30)


def mail(n, at=NOW):
    return Arrival(
        "gmail", f"m{n}", f"t{n}", "mail", "Ravi", f"Plan {n}", "Hi", f"https://m/{n}", at
    )


@needs_server
def test_messages_are_kept_once_and_the_place_moves_with_them():
    async def test(database):
        live = Told()
        mine = PostgresArrivals(database, A, KEYS.of(A), live)
        theirs = PostgresArrivals(database, B, KEYS.of(B))
        await mine.begun("gmail", Begun("5", "box"), afresh=True)
        assert live.take() == []
        older = mail(1, NOW - timedelta(hours=1))
        await mine.keep("gmail", News([older, mail(2)], "7"), LATER)
        assert live.take() == [(A, "arrivals")]
        await mine.keep("gmail", News([older, mail(2)], "7"), LATER)
        assert live.take() == []  # nothing new, so no page is told
        two, one = await mine.recent()
        assert (one.title, two.title, two.link, two.sender) == (
            "Plan 1", "Plan 2", "https://m/2", "Ravi"
        )  # fmt: skip
        assert (await mine.watches())["gmail"].cursor == "7"
        assert await mine.unseen() == 2 and await theirs.recent() == []
        await theirs.seen([one.id])  # not theirs
        await mine.seen([one.id])
        assert live.take() == [(A, "arrivals")] and await mine.unseen() == 1
        await mine.seen([one.id])
        assert live.take() == []
        await asyncio.gather(
            *(mine.keep("gmail", News([mail(3)], "8"), LATER) for _ in range(5))
        )
        assert len(await mine.recent()) == 3

    with_database(test)


@needs_server
def test_renewing_keeps_the_place_and_another_account_starts_afresh():
    async def test(database):
        store = PostgresArrivals(database, A, KEYS.of(A))
        await store.failed("gmail", "Oh", LATER)  # before it ever began
        await store.begun("gmail", Begun("5", "box"), afresh=True)
        await store.keep("gmail", News([mail(1)], "7"), LATER)
        await store.begun("gmail", Begun("9", "box"), afresh=False)
        watch = (await store.watches())["gmail"]
        assert (watch.cursor, watch.problem) == ("7", "") and watch.renewed_at
        await store.begun("gmail", Begun("900", "other"), afresh=True)
        assert (await store.watches())["gmail"].cursor == "900" and await store.recent() == []
        # Off and on again: from now, and what was told stays.
        await store.keep("gmail", News([mail(2)], "901"), LATER)
        await store.turn("gmail", False)
        assert not (await store.watches())["gmail"].on
        await store.forget("gmail")
        assert not (await store.watches())["gmail"].on  # the choice outlives the account
        await store.turn("gmail", True)
        await store.begun("gmail", Begun("950", "other"), afresh=False)
        assert (await store.watches())["gmail"].cursor == "950"

    with_database(test)


@needs_server
def test_who_is_looked_after_and_whose_a_notification_is():
    async def test(database):
        registry = PostgresArrivalRegistry(database)
        stores = {who: PostgresArrivals(database, who, KEYS.of(who)) for who in (A, B)}

        async def due():
            return {d.user_id for d in await registry.due(["gmail"], datetime.now(UTC))}

        assert await due() == set()  # nobody has connected it
        async with database.system_connection() as db:
            await db.executemany(
                "insert into connections (user_id, name, value) values ($1, $2, 'x')",
                [(A, "gmail"), (B, "gmail"), (B, "teams")],
            )
        assert await due() == {A, B}
        for store in stores.values():
            await store.begun("gmail", Begun("1", "shared"), afresh=True)
            await store.keep("gmail", News([], "2"), LATER)
        assert await due() == set()
        assert set(await registry.users_of("gmail", "shared")) == {A, B}
        assert await registry.users_of("gmail", "") == []
        await stores[A].keep("gmail", News([], "3"), SOON)
        assert await due() == {A}
        await registry.postpone(Due(A, "gmail"), LATER)
        assert await due() == set()
        await stores[B].turn("gmail", False)
        assert await due() == set() and await registry.users_of("gmail", "shared") == [A]

    with_database(test)


@needs_server
def test_teams_is_looked_after_only_once_it_is_switched_on():
    async def test(database):
        registry = PostgresArrivalRegistry(database)
        store = PostgresArrivals(database, A, KEYS.of(A))
        async with database.system_connection() as db:
            await db.execute(
                "insert into connections (user_id, name, value) values ($1, 'teams', 'x')", A
            )

        async def due():
            return [d.user_id for d in await registry.due(["gmail", "teams"], datetime.now(UTC))]

        assert await due() == [] and await registry.watching("teams") == []
        await store.turn("teams", True)
        assert await due() == [A] and await registry.watching("teams") == []
        await store.begun("teams", Begun("1:2", "me"), afresh=True)
        assert await registry.watching("teams") == [A] and await registry.watching("gmail") == []
        await store.failed("teams", "Oh", LATER)  # then only the keeper tries
        assert await registry.watching("teams") == []
        await store.keep("teams", News([], "3:2"), LATER)
        assert await registry.watching("teams") == [A]
        await store.turn("teams", False)
        assert await registry.watching("teams") == []

    with_database(test)
