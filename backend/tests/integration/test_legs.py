"""The steps of a question along the team chart, in a real database."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from assistant.application.ports.requests import Exchange, Line
from assistant.domain.entities.leg import Leg
from assistant.domain.entities.timeline import Step
from assistant.domain.policies.access import RequestType
from assistant.infrastructure.persistence.legs import PostgresLegs
from assistant.infrastructure.persistence.requests import PostgresRequests
from assistant.infrastructure.security.knowledge_keys import KnowledgeKeys
from assistant.infrastructure.security.token_store import TokenStore
from tests.integration.test_locks import A, B, needs_server, with_database

SECRET = "zebra"
STEPS = [Step(datetime(2026, 12, 30, tzinfo=UTC), "looked", B, SECRET, places=["mail_summary"],
              found="all", text=SECRET)]  # fmt: skip


def tree():
    root = str(uuid4())
    until = datetime.now(UTC) + timedelta(days=3)
    first = Leg(root, root, "", A, A, f"{SECRET}?", until, [B], trace="t" * 32)
    child = Leg(str(uuid4()), root, root, A, B, f"{SECRET}?", until, wanted=f"- {SECRET}",
                notice=True, team=True)  # fmt: skip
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

        answered = replace(child, status="done", answer=f"{SECRET}!", note=SECRET, attempts=1,
                           wanted=f"- the rest of {SECRET}", trail=STEPS)  # fmt: skip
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
        assert made.notice and (await legs.get(child.id)).notice
        assert new and (made.leg, made.origin) == (child.id, A)
        assert abs(made.expires_at - child.expires_at) < timedelta(seconds=1)

        later = child.expires_at + timedelta(days=2)
        await requests.extend(B, number, later)  # only who asked may
        assert (await requests.get(number)).expires_at == made.expires_at
        await requests.extend(A, number, later)
        await legs.extend(first.id, later)
        assert (await requests.get(number)).expires_at == later
        assert {leg.expires_at for leg in await legs.tree(first.id)} == {later}
        await requests.record(A, B, "question", "needs_owner", number, A)
        await requests.save_exchange(B, Exchange(number, A, "Late?", origin=A))
        await requests.save_steps(A, [number], STEPS)  # not theirs
        assert (await requests.exchange(B, number)).steps == []
        await requests.save_steps(B, [number, str(uuid4())], STEPS)
        assert (await requests.exchange(B, number)).steps == STEPS
        async with database.system_connection() as db:
            assert SECRET not in str(await db.fetch("select * from exchanges"))
        assert (await requests.log_about(B))[0]["origin"] == A
        await legs.forget(first.id)
        assert (await requests.get(number)).leg == ""

        # What is open, and what the owner and their assistant say about it, is the owner's alone.
        number, wanted = str(uuid4()), f"- {SECRET}"
        made, _ = await requests.create(
            number, A, B, topics, "Late?", wanted=wanted, draft="Found."
        )
        assert made.draft == "Found."
        assert (made.wanted, made.talk) == (wanted, [])
        assert await requests.save_draft(number, "", "", f"Do you know {SECRET}?")
        talk = [*(await requests.get(number)).talk, Line("owner", f"Yes, {SECRET}")]
        assert await requests.tell(A, number, talk, "x") is None  # only the owner
        told = await requests.tell(B, number, talk, "Fine")
        assert (told.status, told.draft, told.talk) == ("drafting", "Fine", talk)
        assert await requests.tell(B, number, talk, "x") is None  # one at a time
        assert await requests.save_draft(number, "Better", "", "Done.")
        assert [line.by for line in (await requests.get(number)).talk] == [
            "assistant", "owner", "assistant",
        ]  # fmt: skip
        async with database.system_connection() as db:
            assert SECRET not in str(await db.fetch("select * from bot_requests"))
        assert await requests.decide(B, number, "answered", "Better")
        gone = await requests.get(number)
        assert (gone.wanted, gone.talk, gone.answer) == ("", [], "Better")

        plain, _ = await requests.create(str(uuid4()), A, B, topics, "Late?")
        assert (plain.leg, plain.origin) == ("", "")
        assert plain.expires_at > datetime.now(UTC) + timedelta(hours=23)

    with_database(test)
