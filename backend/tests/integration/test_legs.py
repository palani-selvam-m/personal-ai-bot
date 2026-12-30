"""The steps of a question along the team chart, in a real database."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from assistant.domain.entities.leg import Leg
from assistant.domain.policies.access import RequestType
from assistant.infrastructure.persistence.legs import PostgresLegs
from assistant.infrastructure.persistence.requests import PostgresRequests
from assistant.infrastructure.security.knowledge_keys import KnowledgeKeys
from assistant.infrastructure.security.token_store import TokenStore
from tests.integration.test_locks import A, B, needs_server, with_database

SECRET = "zebra"


def tree():
    root = str(uuid4())
    until = datetime.now(UTC) + timedelta(days=3)
    first = Leg(root, root, "", A, A, f"{SECRET}?", until, [B], trace="t" * 32)
    child = Leg(str(uuid4()), root, root, A, B, f"{SECRET}?", until, wanted=f"- {SECRET}")
    return first, child


@needs_server
def test_steps_are_kept_sealed_and_made_only_once(tmp_path):
    async def test(database):
        legs = PostgresLegs(database, KnowledgeKeys(TokenStore(tmp_path)))
        first, child = tree()
        await legs.begin(first)
        await legs.begin(first)
        passed = replace(first, status="passed")
        assert await legs.save(passed, [child])
        assert await legs.save(passed, [replace(child, id=str(uuid4()))])  # after a restart
        assert await legs.tree(first.id) == [passed, child]
        assert await legs.get("nonsense") is None

        answered = replace(child, status="done", answer=f"{SECRET}!", note=SECRET, attempts=1)
        assert await legs.save(answered)
        assert not await legs.save(replace(answered, status="failed"))  # it has ended
        assert await legs.get(child.id) == answered
        async with database.system_connection() as db:
            assert SECRET not in str(await db.fetch("select * from chain_legs"))
            assert await db.fetchval("select count(*) from chain_legs") == 2

        await legs.forget(child.id)  # only a whole question can go
        assert len(await legs.tree(first.id)) == 2
        await legs.forget(first.id)
        assert await legs.tree(first.id) == []

    with_database(test)


@needs_server
def test_a_card_closes_with_its_question_and_names_who_began_it(tmp_path):
    async def test(database):
        keys = KnowledgeKeys(TokenStore(tmp_path))
        legs, requests = PostgresLegs(database, keys), PostgresRequests(database, keys)
        first, child = tree()
        await legs.begin(first)
        await legs.save(replace(first, status="passed"), [child])
        topics, number = [RequestType.MAIL_SUMMARY], str(uuid4())
        made, new = await requests.create(number, A, B, topics, "Late?", child, A)
        assert new and (made.leg, made.origin) == (child.id, A)
        assert abs(made.expires_at - child.expires_at) < timedelta(seconds=1)
        await requests.record(A, B, "question", "needs_owner", number, A)
        assert (await requests.log_about(B))[0]["origin"] == A
        await legs.forget(first.id)
        assert (await requests.get(number)).leg == ""

        plain, _ = await requests.create(str(uuid4()), A, B, topics, "Late?")
        assert (plain.leg, plain.origin) == ("", "")
        assert plain.expires_at > datetime.now(UTC) + timedelta(days=2)

    with_database(test)
