"""Nothing of one identity reaches another, in a real database. See test_persistence.py."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from functools import partial
from zoneinfo import ZoneInfo

import asyncpg
import pytest

from assistant.application.ports.arrivals import Begun, News
from assistant.application.ports.requests import Exchange
from assistant.domain.entities.action import Outcome
from assistant.domain.entities.answer import Source
from assistant.domain.entities.arrival import Arrival
from assistant.domain.entities.change import Change
from assistant.domain.entities.conversation import SavedMessage
from assistant.domain.entities.identity import LOCAL_USER, Employee, Identity
from assistant.domain.entities.job import Job, Person, Schedule
from assistant.domain.entities.memory import Memory
from assistant.domain.entities.note import Note
from assistant.domain.entities.run import Queued, Run
from assistant.domain.entities.timeline import Step
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import RequestType
from assistant.infrastructure.persistence.actions import PostgresActions
from assistant.infrastructure.persistence.arrivals import PostgresArrivals
from assistant.infrastructure.persistence.changes import PostgresRules
from assistant.infrastructure.persistence.conversations import PostgresConversations
from assistant.infrastructure.persistence.jobs import PostgresJobs
from assistant.infrastructure.persistence.memories import PostgresMemories
from assistant.infrastructure.persistence.notes import PostgresNotes
from assistant.infrastructure.persistence.org_chart import PostgresOrgChart
from assistant.infrastructure.persistence.postgres import MIGRATIONS, Postgres
from assistant.infrastructure.persistence.queue import PostgresQueue
from assistant.infrastructure.persistence.ratings import PostgresRatings
from assistant.infrastructure.persistence.requests import PostgresRequests
from assistant.infrastructure.persistence.runs import PostgresRuns
from assistant.infrastructure.persistence.seal_texts import AFTER, seal_texts
from assistant.infrastructure.persistence.traces import PostgresTraces
from assistant.infrastructure.persistence.vault import Vault, VaultTokenStore
from assistant.infrastructure.security.knowledge_keys import KnowledgeKeys
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.own_data import OwnData, OwnMcp
from tests.integration.test_persistence import (
    ID,
    KEYS,
    SERVER,
    changes_of,
    chats_of,
    jobs_of,
    memories_of,
    needs_server,
    suggestion,
    with_database,
)

A, B = ID["asha"], ID["ravi"]
TABLES = ("memories", "conversations", "messages", "actions", "jobs", "job_messages", "exchanges",
          "bot_rules", "changes", "runs", "arrivals", "watches", "chat_notes",
          "ratings", "queued_questions")
SECRET = "Zanzibar"  # in every text that A saves
NOW = datetime.now(UTC)


async def no_embedding(_):
    return None


async def fill(database, name):
    """One row or more in every table."""
    memories, chats, jobs = (f(database, name) for f in (memories_of, chats_of, jobs_of))
    await memories.add(Memory("rule", f"{SECRET} rule"))
    fact = await memories.add(Memory("fact", f"{SECRET} fact"))
    await memories.add(Memory("playbook", f"{SECRET} steps", f"{SECRET} plan", f"{SECRET} use"))
    chat = str(uuid.uuid4())
    run = Run(str(uuid.uuid4()), chat, f"{SECRET}?", NOW)
    runs = PostgresRuns(database, ID[name], KEYS.of(ID[name]))
    await runs.add(run)
    assert await runs.left() == [run]
    queue = PostgresQueue(database, ID[name], KEYS.of(ID[name]))
    await queue.add(Queued(str(uuid.uuid4()), chat, f"{SECRET} next?", (ID["eli"],)))
    arrivals = PostgresArrivals(database, ID[name], KEYS.of(ID[name]))
    await arrivals.begun("gmail", Begun("1", f"box-{name}", {"secret": SECRET}), afresh=True)
    said = [f"{SECRET} {part}" for part in ("sender", "title", "preview", "link")]
    news = Arrival("gmail", "m1", f"{SECRET} thread", "mail", *said, NOW)
    await arrivals.keep("gmail", News([news], "2"), timedelta(minutes=1))
    record = Source("erp", f"{SECRET} record", f"{SECRET} state")
    asked = SavedMessage("user", f"{SECRET}?", [], [f"{SECRET} warning"], sources=[record])
    trace = uuid.uuid4().hex
    await chats.append(chat, [asked, SavedMessage("assistant", f"{SECRET}.", trace=trace)])
    ratings = PostgresRatings(database, ID[name], KEYS.of(ID[name]))
    await ratings.rate(trace, "down", [])
    await ratings.allow(trace, f"{SECRET} was wrong")
    notes = PostgresNotes(database, ID[name], no_embedding, KEYS.of(ID[name]), 1000)
    await notes.save(chat, [Note(f"{SECRET} title", f"{SECRET} text")], 0)
    (action,) = await PostgresActions(database, ID[name]).add([suggestion("T-1")])
    await PostgresRules(database, ID[name]).choose("teams", {"final": "off"})
    held = Change(
        "teams", "teams_send_message", {"conversationId": SECRET}, "change", f"{SECRET} title",
        f"{SECRET} chat", [["Text", SECRET]], f"{SECRET} text",
    )  # fmt: skip
    changes = changes_of(database, name)
    (change,) = await changes.add([held])
    await changes.claim([change.id])
    await changes.finish(change.id, Outcome("done", f"{SECRET} result"))
    await changes.add([held])
    (job,) = await jobs.add([Job(f"{SECRET} job", Schedule(f"{SECRET}?", ["mon"], "10:00"))], chat)
    await jobs.claim(job)
    await jobs.claim_message(job.id, Person("X", "19:x"), 0, f"{SECRET} message", NOW)
    await jobs.note(job.id, f"{SECRET} progress")
    await jobs.ran(job.id, f"{SECRET} result")
    await jobs.looked(job.id, NOW, f"{SECRET} told")
    way = [Step(NOW, "returned", ID["eli"], SECRET, text=f"{SECRET} step")]
    await jobs.show(job.id, way)
    assert (await jobs.get([job.id]))[0].steps == way
    told = Exchange(
        str(uuid.uuid4()), ID["eli"], f"{SECRET}?", f"{SECRET}.", f"{SECRET} note", steps=way
    )
    await PostgresRequests(database, KEYS).save_exchange(ID[name], told)
    return {"memory": fact, "chat": chat, "action": action, "job": job}


@needs_server
def test_the_database_gives_only_your_rows_even_without_a_filter():
    async def test(database):
        await fill(database, "asha")
        await fill(database, "ravi")
        for table in TABLES:
            async with database.system_connection() as db:
                everyone = await db.fetchval(f"select count(*) from {table}")
            async with database.connection(A) as db:
                mine = await db.fetchval(f"select count(*) from {table}")
            async with database.connection(ID["eli"]) as db:
                assert await db.fetchval(f"select count(*) from {table}") == 0
                assert await db.execute(f"delete from {table}") == "DELETE 0"
            assert mine > 0 and everyone == 2 * mine, table

    with_database(test)


@needs_server
def test_without_an_identity_there_is_nothing():
    async def test(database):
        await fill(database, "asha")
        for nobody in ("", None):
            with pytest.raises(DomainError):
                async with database.connection(nobody):
                    pass
        for given in (None, ""):
            async with database.system_connection() as db:
                await db.execute("select set_config('role', 'tl_app', true)")
                if given is not None:
                    await db.execute("select set_config('app.user_id', $1, true)", given)
                for table in TABLES:
                    assert await db.fetchval(f"select count(*) from {table}") == 0

    with_database(test)


@needs_server
def test_nothing_can_be_saved_under_someone_else_and_no_other_table_is_open():
    async def test(database):
        theirs = await fill(database, "ravi")
        foreign = (
            f"insert into memories (user_id, kind, content) values ('{B}', 'rule', 'x')",
            "insert into messages (conversation_id, role, content) "
            f"values ('{theirs['chat']}', 'user', 'x')",
            f"insert into jobs (user_id, kind, title, details) values ('{B}', 'ask', 'x', 'x')",
            *(
                f"select * from {table}"
                for table in ("app_users", "logins", "connections", "app_connections", "agents",
                              "sharing", "bot_requests", "access_log", "org_chart", "org_changes",
                              "traces", "trace_steps", "chain_legs")
            ),
        )  # fmt: skip
        for statement in foreign:
            with pytest.raises(DomainError, match="not yours"):
                async with database.connection(A) as db:
                    await db.execute(statement)
        # The limits end with the transaction, so the next user of the connection has their own.
        async with database.system_connection() as db:
            assert await db.fetchval("select count(*) from app_users") == len(ID) + 1

    with_database(test)


@needs_server
def test_a_row_put_under_someone_else_cannot_be_opened():
    async def test(database):
        saved = await fill(database, "asha")
        async with database.system_connection() as db:
            for table in ("memories", "conversations", "jobs", "exchanges"):
                await db.execute(f"update {table} set user_id = $1", B)
        for read in (
            memories_of(database, "ravi").all(),
            memories_of(database, "ravi").recall("anything"),
            chats_of(database, "ravi").all(),
            chats_of(database, "ravi").messages(saved["chat"]),
            jobs_of(database, "ravi").recent(),
        ):
            with pytest.raises(DomainError, match="could not be opened"):
                await read

    with_database(test)


@needs_server
def test_the_ids_of_someone_elses_things_are_of_no_use():
    async def test(database):
        theirs = await fill(database, "asha")
        memories, chats, jobs = (f(database, "ravi") for f in (memories_of, chats_of, jobs_of))
        actions = PostgresActions(database, B)
        with pytest.raises(DomainError):
            await memories.update(theirs["memory"])
        with pytest.raises(DomainError):
            await memories.switch(theirs["memory"].id, False)
        await memories.delete(theirs["memory"].id)
        for use in (
            chats.messages(theirs["chat"]),
            chats.append(theirs["chat"], [SavedMessage("user", "Added")]),
        ):
            with pytest.raises(DomainError):
                await use
        await chats.delete(theirs["chat"])
        assert await actions.claim([theirs["action"].id]) == []
        assert not await jobs.close(theirs["job"].id, "cancelled")

        assert [m.active for m in await memories_of(database, "asha").all()] == [True] * 3
        assert len(await chats_of(database, "asha").messages(theirs["chat"])) == 2
        (action,) = await PostgresActions(database, A).recent()
        (job,) = await jobs_of(database, "asha").recent()
        assert (action.status, job.status) == ("waiting", "running")
        assert (job.progress, job.messages[0].text) == (f"{SECRET} progress", f"{SECRET} message")

    with_database(test)


@needs_server
def test_what_one_teaches_is_not_recalled_for_another():
    async def test(database):
        await fill(database, "asha")
        assert await memories_of(database, "ravi").recall(f"{SECRET} plan") == []
        recalled = await memories_of(database, "asha").recall(f"{SECRET} plan")
        assert {m.kind for m in recalled} == {"rule", "fact", "playbook"}
        assert {m.user_id for m in recalled} == {A}

    with_database(test)


async def everything(database):
    async with database.system_connection() as db:
        tables = await db.fetch(
            "select relname from pg_class where relkind = 'r' "
            "and relnamespace = 'public'::regnamespace"
        )
        return "\n".join(
            [str(await db.fetch(f"select t::text from {t['relname']} t")) for t in tables]
        )


@needs_server
def test_no_text_is_readable_in_the_tables():
    async def test(database):
        await fill(database, "asha")
        store = PostgresRequests(database, KEYS)
        request = str(uuid.uuid4())
        await store.create(request, B, A, [RequestType.TASK_STATUS], f"{SECRET}?")
        await store.save_draft(request, f"{SECRET} draft", f"{SECRET} note")
        kept = await store.get(request)
        assert (kept.question, kept.draft) == (f"{SECRET}?", f"{SECRET} draft")
        stored = await everything(database)
        assert "Login tests" in stored  # approval cards are not encrypted, so this can be seen
        assert SECRET not in stored

    with_database(test)


async def before_identities(database):
    """The tables as they were, with what was in them."""
    async with database.system_connection() as db:
        await db.execute("create table schema_migrations (name text primary key)")
        for file in sorted(MIGRATIONS.glob("00[1-5]*.sql")):
            await db.execute(file.read_text("utf-8"))
            await db.execute("insert into schema_migrations values ($1)", file.name)


def with_old_database(test, owner=None):
    async def run():
        name = f"test_{uuid.uuid4().hex}"
        admin = await asyncpg.connect(SERVER)
        address = f"{SERVER.rsplit('/', 1)[0]}/{name}"
        if owner:  # the role is then made by this user, as on Supabase
            await admin.execute("drop role if exists tl_app")
            await admin.execute(
                f"create role {owner} login password 'x' createrole bypassrls createdb"
            )
            await admin.execute(f"grant {owner} to current_user")
            address = address.replace("postgres:test@", f"{owner}:x@")
        await admin.execute(f'create database "{name}"' + (f" owner {owner}" if owner else ""))
        there = await asyncpg.connect(f"{SERVER.rsplit('/', 1)[0]}/{name}")
        await there.execute("create extension vector")
        if owner:
            await there.execute(f"alter schema public owner to {owner}")
        await there.close()
        database = Postgres(address)
        try:
            await before_identities(database)
            await test(database)
        finally:
            await database.close()
            await admin.execute(f'drop database "{name}"')
            if owner:
                await admin.execute(f"drop role if exists tl_app; drop role {owner}")
            await admin.close()

    asyncio.run(run())


OLD = "asha@company.com"


@needs_server
@pytest.mark.parametrize("owner", [None, "like_supabase"])
def test_what_was_there_before_is_converted_and_encrypted(tmp_path, owner):
    """Also as Supabase's own user, which is not a superuser but may create roles."""

    async def test(database):
        store = TokenStore(tmp_path)
        async with database.system_connection() as db:
            user = await db.fetchval(
                "insert into app_users (email, provider, setup_done) values ($1, 'google', true) "
                "returning id::text",
                OLD,
            )
            await db.execute(
                "insert into connections values ($1, 'gmail', $2)",
                user,
                store.seal(json.dumps({"t": 1})),
            )
            for who in ("local", "local", OLD, "stranger@x.com"):
                chat = await db.fetchval(
                    "insert into conversations (id, owner, title) "
                    "values (gen_random_uuid(), $1, $2) returning id",
                    who,
                    f"{SECRET} title",
                )
                await db.execute(
                    "insert into messages (conversation_id, role, content, warnings) "
                    "values ($1, 'user', $2, $3)",
                    chat,
                    f"{SECRET}?",
                    [f"{SECRET} w"],
                )
            for who in ("local", OLD):
                await db.execute(
                    "insert into memories (owner, kind, content) values ($1, 'rule', $2)",
                    who,
                    f"{SECRET} {who}",
                )
                job = await db.fetchval(
                    "insert into jobs (owner, kind, title, details) "
                    "values ($1, 'schedule', $2, $3) returning id",
                    who,
                    f"{SECRET} job",
                    json.dumps({"question": f"{SECRET}?", "days": ["mon"], "time": "10:00"}),
                )
                await db.execute(
                    "insert into job_messages (job_id, chat_id, person, text, state, at) "
                    "values ($1, 'c', 'P', $2, 'sent', now())",
                    job,
                    f"{SECRET} m",
                )
            await db.execute("insert into agents (owner, name) values ($1, 'Asha')", OLD)
            await db.execute("insert into sharing values ($1, 'task_status', 'off')", OLD)
            await db.execute(
                "insert into bot_requests (id, requester, owner, topics, question, expires_at) "
                "values (gen_random_uuid(), 'stranger@x.com', $1, '{task_status}', $2, "
                "now() + interval '1 day')",
                OLD,
                f"{SECRET}?",
            )

        # With another key everything would be lost, so nothing may happen.
        with pytest.raises(DomainError, match="another key"):
            await database.migrate({AFTER: partial(seal_texts, store=TokenStore(tmp_path / "x"))})
        async with database.system_connection() as db:
            count = "select count(*) from conversations where owner = 'local'"
            assert await db.fetchval(count) == 2

        done = await database.migrate({AFTER: partial(seal_texts, store=store)})
        assert done[0] == AFTER
        assert await database.migrate({AFTER: partial(seal_texts, store=store)}) == []
        assert SECRET not in await everything(database)

        keys = KnowledgeKeys(store)

        def of(kind, who):
            return kind(database, who, keys.of(who))

        assert await of(PostgresConversations, LOCAL_USER).all() == []
        (chat,) = await of(PostgresConversations, user).all()
        assert chat.title == f"{SECRET} title"
        (message,) = await of(PostgresConversations, user).messages(chat.id)
        assert (message.content, message.warnings) == (f"{SECRET}?", [f"{SECRET} w"])
        for who, text in ((user, OLD), (LOCAL_USER, "local")):
            (rule,) = await PostgresMemories(database, who, None, keys.of(who)).all()
            assert rule.text == f"{SECRET} {text}"
            (job,) = await of(PostgresJobs, who).recent()
            assert (job.details.question, job.messages[0].text) == (f"{SECRET}?", f"{SECRET} m")
        (request,) = await PostgresRequests(database, keys).waiting(user)
        assert request.question == f"{SECRET}?"

        # At the next sign-in the ERP completes the user that was there, with its connections.
        vault = Vault(database._url)
        try:
            assert vault.from_before(OLD).id == user
            employee = Employee("SS1", OLD, "Asha", True)
            done = vault.confirm(user, employee)
            assert (done.id, done.employee_id, done.ready, done.setup_done) == (
                user, "SS1", True, True,
            )  # fmt: skip
            assert vault.of_employee(employee) == done
            assert vault.from_before(OLD) is None
            assert VaultTokenStore(vault, tmp_path, owner=user).load("gmail") == {"t": 1}
            vault.signed_in(user)
            async with database.system_connection() as db:
                recent = "last_sign_in > now() - interval '1 minute'"
                asked = f"select {recent} from app_users where id = $1"
                assert await db.fetchval(asked, user)
            vault.end(user, active=False)
            assert vault.identity(user).ready is False
            new = vault.confirm("", Employee("SS2", "r@company.com", "Ravi", True))
            assert new.ready and new.id != user
        finally:
            vault.close()

    with_old_database(test, owner)


@needs_server
def test_the_assistants_own_tools_read_only_their_users_rows():
    """Every tool of the MCP server, on the real tables."""

    def office(database, name):
        stores = {
            "conversations": chats_of(database, name),
            "actions": PostgresActions(database, ID[name]),
            "jobs": jobs_of(database, name),
            "memories": memories_of(database, name),
            "rules": PostgresRules(database, ID[name]),
            "changes": changes_of(database, name),
            "arrivals": PostgresArrivals(database, ID[name], KEYS.of(ID[name])),
        }
        return OwnMcp(
            OwnData(
                Identity(ID[name]), ZoneInfo("UTC"), org=PostgresOrgChart(database),
                requests=PostgresRequests(database, KEYS), connections=dict,
                traces=PostgresTraces(database), **stores,
            )
        )  # fmt: skip

    async def test(database):
        kept = await fill(database, "asha")
        async with database.system_connection() as db:
            await db.execute(
                "insert into connections (user_id, name, value) values ($1, 'gmail', $2)", A, SECRET
            )
        requests = PostgresRequests(database, KEYS)
        told = str(uuid.uuid4())
        await requests.save_exchange(A, Exchange(told, ID["eli"], f"{SECRET}?", f"{SECRET}."))
        await requests.record(ID["eli"], A, RequestType.QUESTION, "allowed", told)
        ids = {"autobot_read_chat": kept["chat"], "autobot_read_question": told}

        async def read(name):
            async with office(database, name).tools() as tools:
                assert len(tools) == 12
                return {
                    t.name: str(await t.ainvoke({"id": ids[t.name]} if t.name in ids else {}))
                    for t in tools
                }

        mine, others = await read("asha"), await read("ravi")
        shown = {name for name, text in mine.items() if SECRET in text}
        assert shown == {
            "autobot_my_work", "autobot_past_chats", "autobot_read_chat", "autobot_memory",
            "autobot_read_question", "autobot_waiting_for_me", "autobot_new_messages",
        }  # fmt: skip
        assert "never" in mine["autobot_my_setup"]
        assert "Gmail connected" in others["autobot_connections"]  # but never what is in it
        assert "T-1" in mine["autobot_waiting_for_me"] and "Eli" in mine["autobot_asked_about_me"]
        assert "could not be read" not in str(mine)
        assert not any(SECRET in text or "T-1" in text for text in others.values())
        assert "no longer exists" in others["autobot_read_chat"]
        assert "no longer kept" in others["autobot_read_question"]

    with_database(test)
