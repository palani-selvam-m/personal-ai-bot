"""Needs a throwaway PostgreSQL server with pgvector; skipped without one. For example:

docker run -d -e POSTGRES_PASSWORD=test -p 127.0.0.1:54329:5432 pgvector/pgvector:pg17
TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:54329/postgres

Each test gets a new database there, so DATABASE_URL and its data are never touched.
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest

from assistant.application.ports.jobs import ChatMessage
from assistant.application.ports.requests import Exchange
from assistant.domain.entities.action import Action, Outcome
from assistant.domain.entities.answer import Source
from assistant.domain.entities.change import Change
from assistant.domain.entities.conversation import SavedMessage
from assistant.domain.entities.job import (
    Ask,
    Colleague,
    Job,
    Person,
    Poll,
    Reminder,
    Schedule,
    Watch,
)
from assistant.domain.entities.memory import Memory
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import RequestType, Sharing
from assistant.infrastructure.persistence import postgres as postgres_module
from assistant.infrastructure.persistence.actions import PostgresActions
from assistant.infrastructure.persistence.changes import PostgresChanges, PostgresRules
from assistant.infrastructure.persistence.conversations import PostgresConversations
from assistant.infrastructure.persistence.jobs import PostgresJobRegistry, PostgresJobs
from assistant.infrastructure.persistence.memories import PostgresMemories
from assistant.infrastructure.persistence.postgres import Postgres
from assistant.infrastructure.persistence.requests import PostgresRequests
from assistant.infrastructure.persistence.turns import PostgresTurns
from assistant.infrastructure.security.knowledge_keys import KnowledgeKeys
from assistant.infrastructure.security.token_store import TokenStore

SERVER = os.environ.get("TEST_DATABASE_URL", "")
ID = {n: str(uuid.uuid5(uuid.NAMESPACE_URL, n)) for n in ("asha", "ravi", "eli", "dev", "karthik")}
KEYS = KnowledgeKeys(TokenStore(None, "0" * 43 + "="))
needs_server = pytest.mark.skipif(not SERVER, reason="TEST_DATABASE_URL is not set")


class Embedder:
    """Points each text in the direction of the first word it knows."""

    def __init__(self):
        self.asked = []

    async def __call__(self, text):
        self.asked.append(text)
        vector = [0.001] * 1536
        for i, word in enumerate(("saturday", "invoice", "crash")):
            if word in text.lower():
                vector[i] = 1.0
        return vector


def memories_of(database, name, embed=None):
    return PostgresMemories(database, ID[name], embed or Embedder(), KEYS.of(ID[name]))


def chats_of(database, name):
    return PostgresConversations(database, ID[name], KEYS.of(ID[name]))


def changes_of(database, name):
    return PostgresChanges(database, ID[name], KEYS.of(ID[name]))


def jobs_of(database, name):
    return PostgresJobs(database, ID[name], KEYS.of(ID[name]))


def with_database(test):
    async def run():
        name = f"test_{uuid.uuid4().hex}"
        admin = await asyncpg.connect(SERVER)
        await admin.execute(f'create database "{name}"')
        database = Postgres(f"{SERVER.rsplit('/', 1)[0]}/{name}")
        try:
            assert await database.migrate() == [
                "001_memory.sql",
                "002_actions.sql",
                "003_jobs.sql",
                "004_agents.sql",
                "005_connections.sql",
                "006_identity.sql",
                "007_org_chart.sql",
                "008_ui.sql",
                "009_exchanges.sql",
                "010_job_checks.sql",
                "011_traces.sql",
                "012_chain.sql",
                "013_talk.sql",
                "014_timeline.sql",
                "015_poll.sql",
                "016_notice.sql",
                "017_team.sql",
                "018_memory_without_vector.sql",
                "019_control.sql",
                "020_mail_rules.sql",
                "021_runs.sql",
                "021_servers.sql",
                "022_arrivals.sql",
                "023_chat_notes.sql",
                "024_ratings.sql", "025_queue.sql",
            ]
            assert await database.migrate() == []
            async with database.system_connection() as db:
                for email, user_id in ID.items():
                    await db.execute(
                        "insert into app_users (id, employee_id, erp_user, name) "
                        "values ($1, $2, $3, $4)",
                        user_id, f"E-{email}", email, email.title(),
                    )  # fmt: skip
            await test(database)
        finally:
            await database.close()
            await admin.execute(f'drop database "{name}"')
            await admin.close()

    asyncio.run(run())


@needs_server
def test_memories_are_kept_changed_and_deleted():
    async def test(database):
        memories = memories_of(database, "asha")
        rule = await memories.add(Memory("rule", " Reply in short sentences. "))
        fact = await memories.add(Memory("fact", "Ravi leads testing."))
        assert (rule.text, bool(rule.id)) == ("Reply in short sentences.", True)
        changed = await memories.update(Memory("fact", "John leads testing.", id=fact.id))
        assert await memories.all() == [changed, rule]
        await memories.delete(rule.id)
        assert await memories.all() == [changed]
        with pytest.raises(DomainError, match="no longer exists"):
            await memories.update(rule)
        with pytest.raises(DomainError, match="title"):
            await memories.add(Memory("playbook", "1. Look."))

    with_database(test)


@needs_server
def test_recall_gives_every_rule_but_only_the_closest_facts_and_whole_playbooks():
    async def test(database):
        embedder = Embedder()
        memories = memories_of(database, "asha", embedder)
        steps = "\n".join(f"{i}. Check item {i}." for i in range(1, 60))
        await memories.add(Memory("rule", "Pending Review is not overdue."))
        await memories.add(Memory("playbook", steps, "Saturday review", "approving Saturdays"))
        await memories.add(Memory("fact", "Invoice numbers start with INV."))
        embedder.asked.clear()
        assert len(await memories.recall("anything")) == 3
        assert embedder.asked == []  # everything fits, so nothing had to be compared

        for i in range(8):
            await memories.add(Memory("fact", f"Crash number {i}."))
        found = await memories.recall("What do invoices start with?")
        facts = [m.text for m in found if m.kind == "fact"]
        assert facts[0] == "Invoice numbers start with INV."
        assert len(facts) == 8
        assert [m.text for m in found if m.kind == "rule"] == ["Pending Review is not overdue."]
        assert [m.text for m in found if m.kind == "playbook"] == [steps]

    with_database(test)


@needs_server
def test_what_is_switched_off_is_kept_but_not_recalled():
    async def test(database):
        embedder = Embedder()
        memories = memories_of(database, "asha", embedder)
        rule = await memories.add(Memory("rule", "Be brief.", origin="chat"))
        for i in range(9):
            fact = await memories.add(Memory("fact", f"Crash number {i}."))
        assert (rule.active, rule.origin, bool(rule.created_at)) == (True, "chat", True)
        embedder.asked.clear()
        for memory in (rule, fact):
            await memories.switch(memory.id, False)
        found = await memories.recall("crash")
        assert [m.kind for m in found] == ["fact"] * 8 and fact.id not in {m.id for m in found}
        assert embedder.asked == []  # the eight that are left all fit
        assert len(await memories.all()) == 10
        changed = await memories.update(Memory("rule", "Be very brief.", id=rule.id))
        assert (changed.active, changed.origin) == (False, "chat")  # editing keeps both
        await memories.switch(rule.id, True)
        assert "Be very brief." in {m.text for m in await memories.recall("crash")}

    with_database(test)


@needs_server
def test_a_model_that_cannot_compare_texts_saves_everything_and_recalls_the_latest():
    async def no_vector(text):
        return None

    async def test(database):
        before = memories_of(database, "asha")
        for i in range(9):
            await before.add(Memory("fact", f"Crash number {i}."))
        memories = memories_of(database, "asha", no_vector)
        await memories.add(Memory("playbook", "1. Look.", "Review", "reviewing"))
        await memories.add(Memory("fact", "Invoice numbers start with INV."))
        await memories.add(Memory("rule", "Be brief."))
        found = await memories.recall("crash")
        assert [m.text for m in found if m.kind == "rule"] == ["Be brief."]
        assert [m.text for m in found if m.kind == "playbook"] == ["1. Look."]
        facts = [m.text for m in found if m.kind == "fact"]
        latest = [f"Crash number {i}." for i in range(8, 1, -1)]
        assert facts == ["Invoice numbers start with INV.", *latest]

        # Back with a model that compares: what was saved meanwhile is found by its meaning too.
        for i in range(9):
            await before.add(Memory("fact", f"Crash again {i}."))
        found = await before.recall("What do invoices start with?")
        assert [m.text for m in found if m.kind == "fact"][0] == "Invoice numbers start with INV."

    with_database(test)


@needs_server
def test_an_action_knows_the_chat_it_was_suggested_in():
    async def test(database):
        actions = PostgresActions(database, ID["asha"])
        first, second = await actions.add([suggestion("T-1"), suggestion("T-2")])
        chat = str(uuid.uuid4())
        reply = SavedMessage("assistant", "Two.", actions=[first.id])
        await chats_of(database, "asha").append(chat, [SavedMessage("user", "Tasks?"), reply])
        found = {a.id: a.conversation_id for a in await actions.recent()}
        assert found == {first.id: chat, second.id: ""}

    with_database(test)


@needs_server
def test_users_cannot_reach_each_others_data():
    async def test(database):
        mine = memories_of(database, "asha")
        theirs = memories_of(database, "ravi")
        secret = await mine.add(Memory("fact", "Mine."))
        assert await theirs.all() == await theirs.recall("Mine.") == []
        await theirs.delete(secret.id)
        with pytest.raises(DomainError):
            await theirs.update(Memory("fact", "Changed.", id=secret.id))
        assert await mine.all() == [secret]

        chat = str(uuid.uuid4())
        my_chats = chats_of(database, "asha")
        their_chats = chats_of(database, "ravi")
        await my_chats.append(chat, [SavedMessage("user", "Hi")])
        with pytest.raises(DomainError):
            await their_chats.messages(chat)
        with pytest.raises(DomainError):
            await their_chats.append(chat, [SavedMessage("user", "Added")])
        await their_chats.delete(chat)
        assert await their_chats.all() == []
        assert await my_chats.messages(chat) == [SavedMessage("user", "Hi")]

    with_database(test)


@needs_server
def test_chats_are_kept_in_order_and_deleted_after_30_days():
    async def test(database):
        chats = chats_of(database, "asha")
        old, new = str(uuid.uuid4()), str(uuid.uuid4())
        records = [Source("erp", "T-1", "Working", "https://erp/T-1"), Source("gmail", "Hi")]
        reply = SavedMessage(
            "assistant", "A", ["get_list"], ["w"], [str(uuid.uuid4())], sources=records
        )
        first = [SavedMessage("user", "x " * 90), reply]
        second = [SavedMessage("user", "More?"), SavedMessage("assistant", "No.")]
        await chats.append(old, first)
        await chats.append(new, first)
        await chats.append(new, second)
        assert await chats.messages(new) == first + second

        async def age(chat, days):
            async with database.system_connection() as db:
                await db.execute(
                    "update conversations set updated_at = now() - make_interval(days => $2) "
                    "where id = $1",
                    uuid.UUID(chat),
                    days,
                )

        await age(old, 29)
        assert [c.id for c in await chats.all()] == [new, old]
        await age(old, 31)
        (left,) = await chats.all()
        assert (left.id, len(left.title)) == (new, 80)
        async with database.system_connection() as db:
            assert await db.fetchval("select count(*) from messages") == 4

    with_database(test)


def suggestion(record):
    return Action(
        doctype="Task",
        record=record,
        decision="approve",
        title="Login tests (due 2026-12-05)",
        person="Ravi",
        from_state="Pending Review",
        to_state="Completed",
        modified="2026-12-05 10:00:00",
        reason="Says what was tested.",
        needs_attention=True,
    )


@needs_server
def test_an_action_can_be_claimed_only_once_and_only_by_its_owner():
    async def test(database):
        actions = PostgresActions(database, ID["asha"])
        theirs = PostgresActions(database, ID["ravi"])
        first, second = await actions.add([suggestion("T-1"), suggestion("T-2")])
        ids = [first.id, second.id]
        assert (first.status, first.needs_attention, first.person) == ("waiting", True, "Ravi")
        assert await theirs.get(ids) == await theirs.claim(ids) == await theirs.recent() == []
        await theirs.dismiss(ids)

        both = await asyncio.gather(actions.claim([first.id]), actions.claim([first.id]))
        assert sorted(len(claimed) for claimed in both) == [0, 1]
        await actions.dismiss([first.id])  # too late
        await actions.finish(first.id, Outcome("done", "Now Completed."))
        await actions.finish(first.id, Outcome("failed", "Late."))
        await actions.dismiss([second.id])
        assert await actions.claim(ids) == []
        kept = [(a.status, a.result) for a in await actions.get(ids)]
        assert kept == [("done", "Now Completed."), ("dismissed", "")]
        assert [a.id for a in await actions.recent()] == ids[::-1]

        looked, redone = await actions.add([suggestion("T-3"), suggestion("T-4")])
        ids = [looked.id, redone.id]
        await actions.claim(ids)
        await actions.settle(ids, "Too early")
        for action_id in ids:
            await actions.finish(action_id, Outcome("unknown", "Unclear."))
        (failed,) = await actions.add([suggestion("T-5")])
        await actions.claim([failed.id])
        await actions.finish(failed.id, Outcome("failed", "Refused."))
        await actions.settle([failed.id], "It was done.")
        assert (await actions.get([failed.id]))[0].status == "failed"
        await actions.reopen([failed.id])
        assert (await actions.get([failed.id]))[0].status == "waiting"
        await theirs.settle(ids, "Not mine")
        await theirs.reopen(ids)
        await actions.settle([looked.id], "It was done.")
        await actions.reopen(ids)
        kept = [(a.status, a.result, a.decided_at is None) for a in await actions.get(ids)]
        assert kept == [("done", "It was done.", False), ("waiting", "", True)]

    with_database(test)


@needs_server
def test_old_and_replaced_suggestions_cannot_be_confirmed():
    async def test(database):
        actions = PostgresActions(database, ID["asha"])

        async def age(action, column, hours):
            async with database.system_connection() as db:
                await db.execute(
                    f"update actions set {column} = now() - make_interval(hours => $2) "
                    "where id = $1",
                    uuid.UUID(action.id),
                    hours,
                )

        (replaced,) = await actions.add([suggestion("T-1")])
        (newer,) = await actions.add([suggestion("T-1")])
        assert await actions.claim([replaced.id]) == []
        await age(newer, "created_at", 25)
        assert await actions.claim([newer.id]) == []
        (cut_off,) = await actions.add([suggestion("T-2")])
        await actions.claim([cut_off.id])
        await age(cut_off, "decided_at", 1)
        stored = await actions.get([replaced.id, newer.id, cut_off.id])
        assert [a.status for a in stored] == ["dismissed", "expired", "unknown"]

    with_database(test)


SOON = datetime(2027, 1, 4, 11, tzinfo=UTC)
RAVI = Person("Ravi Kumar", "19:ravi")
QUESTION = Ask([RAVI], "How far is it?", SOON + timedelta(days=1), [Reminder(SOON, "Any news?")])


@needs_server
def test_a_job_is_kept_started_once_and_ended_once():
    async def test(database):
        jobs, theirs = jobs_of(database, "asha"), jobs_of(database, "ravi")
        chat = str(uuid.uuid4())
        watch = Watch("Task", "T-1", "Login", "Ravi", "Working", ["Completed"], SOON)
        weekly = Schedule("What is overdue?", ["mon"], "10:00")
        details = [QUESTION, watch, weekly]
        added = await jobs.add([Job("A job", d) for d in details], chat)
        assert [j.details for j in added] == details
        assert {(j.status, j.conversation_id) for j in added} == {("waiting", chat)}
        first, second, _ = added
        assert await theirs.get([first.id]) == await theirs.recent() == []
        assert not await theirs.claim(first)
        assert not await theirs.close(first.id, "dismissed")

        both = await asyncio.gather(jobs.claim(first), jobs.claim(first))
        assert sorted(both) == [False, True]
        assert [j.id for j in await jobs.running()] == [first.id]
        assert not await jobs.close(first.id, "dismissed")  # too late
        assert not await jobs.close(second.id, "cancelled")  # it never ran
        await jobs.note(first.id, "0 of 1 replied")
        await jobs.checked(first.id, SOON, SOON + timedelta(minutes=10))
        await theirs.checked(first.id, SOON, SOON)
        await jobs.checked(second.id, SOON, SOON)  # it does not run
        kept, other = await jobs.get([first.id, second.id])
        assert (kept.checked_at, kept.next_at) == (SOON, SOON + timedelta(minutes=10))
        assert other.next_at is None
        assert await jobs.close(first.id, "done", "Ravi says: Friday.")
        assert not await jobs.close(first.id, "cancelled")
        (ended,) = await jobs.get([first.id])
        assert (ended.status, ended.result, ended.unseen) == ("done", "Ravi says: Friday.", True)
        assert ended.next_at is None
        await jobs.seen([first.id])
        assert not (await jobs.get([first.id]))[0].unseen

        async with database.system_connection() as db:
            await db.execute("update jobs set created_at = now() - interval '25 hours'")
        assert not await jobs.claim(second)
        assert (await jobs.get([second.id]))[0].status == "expired"

    with_database(test)


@needs_server
def test_a_regular_check_keeps_what_it_told_and_how_often_it_failed():
    async def test(database):
        jobs, theirs = jobs_of(database, "asha"), jobs_of(database, "ravi")
        poll = Poll("Any wishes?", 0, ["0 9 * * *"], "every day at 9", SOON, "once")
        (job,) = await jobs.add([Job("Wishes", poll)], None)
        assert (job.details, job.told, job.misses, job.looked_at) == (poll, "", 0, None)
        assert not await jobs.looked(job.id, SOON, "too early")
        await jobs.claim(job)
        assert [await jobs.missed(job.id) for _ in range(2)] == [1, 2]
        assert await theirs.missed(job.id) == 0
        assert not await theirs.looked(job.id, SOON, "x")
        assert await jobs.looked(job.id, SOON, "Meena: HBD")
        (kept,) = await jobs.get([job.id])
        assert (kept.told, kept.misses, kept.looked_at) == ("Meena: HBD", 0, SOON)
        await jobs.close(job.id, "cancelled")
        assert not await jobs.looked(job.id, SOON, "x")
        assert await jobs.missed(job.id) == 0

    with_database(test)


@needs_server
def test_a_message_is_claimed_once_and_only_while_the_job_runs():
    async def test(database):
        jobs = jobs_of(database, "asha")
        (job,) = await jobs.add([Job("Ask", QUESTION)], None)

        async def claim(step):
            return await jobs.claim_message(job.id, RAVI, step, "How far is it?", SOON)

        assert not await claim(0)  # not confirmed
        await jobs.claim(job)
        assert not await jobs_of(database, "ravi").claim_message(job.id, RAVI, 0, "x", SOON)
        assert sorted(await asyncio.gather(claim(0), claim(0))) == [False, True]
        await jobs.settle_message(job.id, RAVI, 0, "sent")
        await jobs.settle_message(job.id, RAVI, 0, "failed", "late")
        replies = [ChatMessage("1", False, "Friday", SOON + timedelta(minutes=5))]
        await jobs.add_replies(job.id, RAVI, replies)
        await jobs.add_replies(job.id, RAVI, replies)
        (kept,) = await jobs.get([job.id])
        assert [(m.state, m.text, m.note) for m in kept.messages] == [
            ("sent", "How far is it?", ""),
            ("received", "Friday", ""),
        ]
        await jobs.close(job.id, "cancelled")
        assert not await claim(1)

    with_database(test)


@needs_server
def test_other_database_users_see_nothing():
    """Supabase's public API reads as such a user."""

    async def test(database):
        await memories_of(database, "asha").add(Memory("fact", "Private."))
        role = f"visitor_{uuid.uuid4().hex}"
        async with database.system_connection() as db:
            await db.execute(
                f"create role {role}; grant select on all tables in schema public to {role}; "
                f"set local role {role}"
            )
            for table in (
                "memories",
                "conversations",
                "messages",
                "actions",
                "jobs",
                "job_messages",
                "app_users",
                "logins",
                "schema_migrations",
            ):
                assert await db.fetchval(f"select count(*) from {table}") == 0
            await db.execute(
                f"reset role; revoke all on all tables in schema public from {role}; "
                f"drop role {role}"
            )

    with_database(test)


@needs_server
def test_missing_tables_say_what_to_run():
    async def run():
        database = Postgres(f"{SERVER.rsplit('/', 1)[0]}/template1")
        try:
            with pytest.raises(DomainError, match="cli.migrate"):
                await memories_of(database, "asha").all()
        finally:
            await database.close()

    asyncio.run(run())


def test_an_unreachable_database_is_not_tried_again_at_once(monkeypatch):
    tries = []

    async def refuse(*args, **kwargs):
        tries.append(1)
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr(postgres_module.asyncpg, "create_pool", refuse)
    memories = memories_of(Postgres("postgresql://u:hidden@localhost/x"), "asha")

    async def run():
        for _ in range(3):
            with pytest.raises(DomainError, match="connect to the database.*refused"):
                await memories.recall("x")

    asyncio.run(run())
    assert len(tries) == 1


def test_a_malformed_address_is_not_repeated_in_the_error():
    async def run():
        with pytest.raises(DomainError) as caught:
            await Postgres("postgresql://u:hidden@host:not-a-port/x").migrate()
        assert "hidden" not in str(caught.value)

    asyncio.run(run())


def test_remote_databases_are_always_encrypted():
    encryption = postgres_module._encryption
    assert encryption("postgresql://u:p@db.example.com/x") == {"ssl": "require"}
    assert encryption("postgresql://u:p@localhost/x") == {}


@needs_server
def test_the_scheduler_finds_whose_job_it_is():
    @with_database
    async def test(database):
        details = Schedule("Overdue?", ["mon"], "10:00")
        for owner in ("asha", "ravi"):
            store = jobs_of(database, owner)
            [job] = await store.add([Job("Weekly", details)], None)
            await store.add([Job("Never confirmed", details)], None)
            assert await store.claim(job)

        registry = PostgresJobRegistry(database, KEYS)
        running = await registry.running()
        assert [job.title for job in running] == ["Weekly", "Weekly"]
        owners = [await registry.owner(job.id) for job in running]
        assert owners == [ID["asha"], ID["ravi"]]
        assert await registry.owner(str(uuid.uuid4())) is None
        # Each user still sees only their own.
        assert await jobs_of(database, "asha").get([running[1].id]) == []


@needs_server
def test_questions_between_people():
    async def test(database):
        store = PostgresRequests(database, KEYS)
        eli = await store.save_profile(ID["eli"], "Eli", "Designer", ["Banner"])
        again = await store.save_profile(ID["eli"], "Eli T", "Designer", None)
        assert (again.bot_id, again.projects) == (eli.bot_id, ["Banner"])
        assert (await store.profile_of(eli.bot_id)).name == "Eli T"
        assert await store.profile_of("nonsense") is None
        assert set(await store.profiles([ID["eli"], ID["dev"]])) == {ID["eli"]}
        assert (await store.people([ID["eli"]]))[ID["eli"]].email == "eli"

        await store.save_sharing(ID["eli"], RequestType.TASK_STATUS, Sharing.ASK)
        await store.save_sharing(ID["eli"], RequestType.TASK_STATUS, Sharing.OFF)
        assert await store.sharing(ID["eli"]) == {RequestType.TASK_STATUS: Sharing.OFF}
        assert await store.sharing(ID["dev"]) == {}

        ids = [str(uuid.uuid4()) for _ in range(4)]
        topics = [RequestType.MESSAGES_SUMMARY]
        made = [await store.create(i, ID["karthik"], ID["eli"], topics, "Late?") for i in ids]
        assert all(new for _, new in made)
        same, new = await store.create(ids[0], ID["karthik"], ID["eli"], topics, "Other?")
        assert (same.question, new) == ("Late?", False)
        assert len(await store.drafting()) == len(await store.waiting(ID["eli"])) == 4
        assert await store.waiting(ID["karthik"]) == []

        assert await store.save_draft(ids[0], "Draft", "note")
        assert not await store.save_draft(ids[0], "Late draft", "")
        assert await store.redraft(ID["dev"], ids[0]) is None
        again = await store.redraft(ID["eli"], ids[0])
        assert (again.status, again.draft, again.question) == ("drafting", "Draft", "Late?")
        assert await store.redraft(ID["eli"], ids[0]) is None  # being written already
        assert await store.save_draft(ids[0], "New draft", "")
        assert not await store.decide(ID["dev"], ids[0], "answered", "x")
        assert await store.decide(ID["eli"], ids[0], "answered", "No.")
        assert not await store.decide(ID["eli"], ids[0], "rejected", "")
        kept = await store.get(ids[0])
        assert (kept.status, kept.answer, kept.question, kept.draft) == ("answered", "No.", "", "")

        await store.withdraw(ID["dev"], ids[0])
        assert (await store.get(ids[0])).answer == "No."
        await store.withdraw(ID["karthik"], ids[0])
        await store.withdraw(ID["karthik"], ids[1])
        assert [(await store.get(i)).status for i in ids[:2]] == ["answered", "withdrawn"]
        assert (await store.get(ids[0])).answer == (await store.get(ids[1])).question == ""

        async with database.system_connection() as db:
            await db.execute(
                "update bot_requests set expires_at = now() - interval '1 second' where id = $1",
                uuid.UUID(ids[2]),
            )
        assert not await store.decide(ID["eli"], ids[2], "answered", "Too late")
        assert [r.id for r in await store.waiting(ID["eli"])] == [ids[3]]
        late = await store.get(ids[2])
        assert (late.status, late.question) == ("expired", "")

        told = str(uuid.uuid4())
        for key in (told, ids[3]):
            await store.save_exchange(ID["eli"], Exchange(key, ID["karthik"], "Late?"))
        await store.save_exchange(ID["eli"], Exchange(told, ID["karthik"], "Other?", "No.", "n"))
        kept = await store.exchange(ID["eli"], told)
        assert (kept.question, kept.answer, kept.note) == ("Late?", "No.", "n")
        assert await store.exchange(ID["karthik"], told) is None
        with pytest.raises(DomainError):
            await store.save_exchange(ID["dev"], Exchange(told, ID["karthik"], "x", "Mine"))
        await store.withdraw(ID["karthik"], ids[3])  # taken back before it was answered
        assert await store.exchange(ID["eli"], ids[3]) is None
        async with database.system_connection() as db:
            await db.execute("update exchanges set at = now() - interval '31 days'")
        assert await store.exchange(ID["eli"], told) is None

        await store.record(ID["karthik"], ID["eli"], RequestType.TASK_STATUS, "allowed", told)
        (row,) = await store.log_about(ID["eli"])
        assert (row["requester"], row["request"], row["outcome"]) == (
            ID["karthik"],
            "task_status",
            "allowed",
        )
        assert row["exchange"] == told
        assert await store.log_about(ID["karthik"]) == []

        jobs = jobs_of(database, "karthik")
        details = Colleague("Eli", "eli", "Late?", ["messages_summary"], datetime.now(UTC))
        (job,) = await jobs.add([Job("Ask Eli", details)], None)
        assert (await jobs.get([job.id]))[0].details == details

    with_database(test)


@needs_server
def test_a_chat_keeps_the_title_its_user_gave_it():
    async def test(database):
        asha, ravi = chats_of(database, "asha"), chats_of(database, "ravi")
        chat = str(uuid.uuid4())
        await asha.append(chat, [SavedMessage("user", "What is overdue?")])
        (before,) = await asha.all()
        await asha.rename(chat, "  Release \n review ")
        (after,) = await asha.all()
        assert (after.title, after.updated_at) == ("Release review", before.updated_at)
        await asha.append(chat, [SavedMessage("user", "And now?")])
        assert [c.title for c in await asha.all()] == ["Release review"]
        with pytest.raises(DomainError, match="empty"):
            await asha.rename(chat, "  ")
        with pytest.raises(DomainError, match="no longer exists"):
            await ravi.rename(chat, "Mine")
        assert [c.title for c in await asha.all()] == ["Release review"]
        async with database.system_connection() as db:
            assert "Release" not in await db.fetchval("select title from conversations")

    with_database(test)


@needs_server
def test_a_change_waits_for_its_owner_and_is_claimed_once():
    async def test(database):
        store, other = changes_of(database, "asha"), changes_of(database, "ravi")
        args = {"conversationId": "19:x", "index": 1}
        draft = Change("teams", "teams_send_message", args, "change", "Send", "Team", text="Hi")
        kept, second = await store.add([draft, draft])
        assert (kept.args, kept.text, kept.status) == (args, "Hi", "waiting")
        chat = str(uuid.uuid4())
        said = SavedMessage("assistant", "It waits.", changes=[kept.id])
        await chats_of(database, "asha").append(chat, [said])
        assert (await chats_of(database, "asha").messages(chat))[0].changes == [kept.id]
        listed = {c.id: c.conversation_id for c in await store.recent()}
        assert listed == {kept.id: chat, second.id: ""}

        assert await other.get([kept.id]) == [] and await other.claim([kept.id]) == []
        await other.reword(kept.id, "Not mine")
        await store.reword(kept.id, "Hello")
        (running,) = await store.claim([kept.id])
        assert (running.text, running.status) == ("Hello", "running")
        assert await store.claim([kept.id]) == []
        await store.reword(kept.id, "Too late")
        await store.finish(kept.id, Outcome("done", "Sent."))
        (done,) = await store.get([kept.id])
        assert (done.text, done.status, done.result) == ("Hello", "done", "Sent.")

        looked, redone = await store.add([draft, draft])
        ids = [looked.id, redone.id]
        await store.claim(ids)
        for change_id in ids:
            await store.finish(change_id, Outcome("unknown", "Unclear."))
        await other.reopen(ids)
        await store.settle([looked.id], "It was done.")
        await store.reopen(ids)
        after = [(c.status, c.result, c.text) for c in await store.get(ids)]
        assert after == [("done", "It was done.", "Hi"), ("waiting", "", "Hi")]

        async with database.system_connection() as db:
            await db.execute("update changes set created_at = now() - interval '25 hours'")
        assert await store.claim([second.id]) == []
        assert (await store.get([second.id]))[0].status == "expired"
        async with database.system_connection() as db:
            await db.execute("update changes set created_at = now() - interval '31 days'")
        assert await store.recent() == []

        rules = PostgresRules(database, ID["asha"])
        await rules.choose("gmail", {"change": "ask", "final": "ask"})
        await rules.choose("gmail", {"change": "off", "final": "off"})
        chosen = {("gmail", "change"): "off", ("gmail", "final"): "off"}
        assert await rules.chosen() == chosen
        assert await PostgresRules(database, ID["ravi"]).chosen() == {}
        with pytest.raises(DomainError):
            await rules.choose("gmail", {"change": "allow", "final": "always"})
        assert await rules.chosen() == chosen  # all or none

    with_database(test)


@needs_server
def test_two_servers_share_passes_and_turns():
    async def test(database):
        one, two = PostgresTurns(database), PostgresTurns(database)
        assert await one.spend("pass-1", 60) and not await two.spend("pass-1", 60)
        async with one.only("chain:a") as mine:
            async with two.only("chain:a") as theirs:
                assert mine and not theirs
        async with two.only("chain:a") as free:
            assert free  # given back

    with_database(test)
