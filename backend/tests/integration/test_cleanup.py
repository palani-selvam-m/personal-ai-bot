"""What is deleted after a while, and what tells the pages. Server: see test_persistence.py."""

import uuid
from datetime import UTC, datetime, timedelta

from assistant.application.ports.arrivals import News
from assistant.application.ports.requests import Exchange, Line
from assistant.domain.entities.action import Outcome
from assistant.domain.entities.arrival import Arrival
from assistant.domain.entities.change import Change
from assistant.domain.entities.conversation import SavedMessage
from assistant.domain.entities.job import Job, Person, Watch
from assistant.domain.entities.memory import Memory
from assistant.domain.entities.run import Queued, Run
from assistant.domain.policies.access import RequestType, Sharing
from assistant.infrastructure.persistence.actions import PostgresActions
from assistant.infrastructure.persistence.arrivals import PostgresArrivals
from assistant.infrastructure.persistence.changes import PostgresChanges
from assistant.infrastructure.persistence.cleanup import Cleanup
from assistant.infrastructure.persistence.conversations import PostgresConversations
from assistant.infrastructure.persistence.jobs import PostgresJobs
from assistant.infrastructure.persistence.memories import PostgresMemories
from assistant.infrastructure.persistence.queue import PostgresQueue
from assistant.infrastructure.persistence.ratings import PostgresRatings
from assistant.infrastructure.persistence.requests import PostgresRequests
from assistant.infrastructure.persistence.runs import PostgresRuns
from tests.integration.test_persistence import (
    ID,
    KEYS,
    Embedder,
    needs_server,
    suggestion,
    with_database,
)

A, B = ID["asha"], ID["ravi"]
NOW = datetime.now(UTC)
CARD = Change("teams", "teams_send_message", {}, "change", "Send", "Ravi", [], "Hi")


def new():
    return str(uuid.uuid4())


def watch():
    until = NOW + timedelta(days=1)
    return Job("Watch", Watch("Task", "T-1", "Plan", "Ravi", "Open", ["Done"], until))


async def set_age(database, table, row_id, **ages):
    """Moves these times of a row so many days into the past."""
    async with database.system_connection() as db:
        for column, days in ages.items():
            await db.execute(
                f"update {table} set {column} = now() - $2::interval where id = $1",
                uuid.UUID(row_id),
                timedelta(days=days),
            )


@needs_server
def test_each_kind_goes_just_after_its_time_and_the_report_says_how_many():
    async def test(database):
        cipher = KEYS.of(A)
        chats = PostgresConversations(database, A, cipher)
        jobs = PostgresJobs(database, A, cipher)
        requests = PostgresRequests(database, KEYS)
        young, old = {}, {}
        for kept, days in ((young, -0.1), (old, 0.1)):
            chat = kept["conversations"] = new()
            await chats.append(chat, [SavedMessage("user", "Hi")])
            await set_age(database, "conversations", chat, updated_at=30 + days)
            (change,) = await PostgresChanges(database, A, cipher).add([CARD])
            await set_age(database, "changes", change.id, created_at=30 + days)
            kept["changes"] = change.id
            (job,) = await jobs.add([watch()], None)
            await jobs.claim(job)
            await jobs.claim_message(job.id, Person("Ravi", "19:r"), 0, "Hi", NOW)
            await jobs.close(job.id, "done", "Done")
            await set_age(database, "jobs", job.id, finished_at=30 + days, created_at=60)
            kept["jobs"] = job.id
            request = kept["bot_requests"] = new()
            await requests.create(request, B, A, [RequestType.TASK_STATUS], "Late?")
            await requests.decide(A, request, "answered", "No")
            await set_age(database, "bot_requests", request, decided_at=30 + days, expires_at=60)
            exchange = kept["exchanges"] = new()
            await requests.save_exchange(A, Exchange(exchange, B, "Late?", "No", ""))
            (action,) = await PostgresActions(database, A).add([suggestion(f"T-{days}")])
            await set_age(database, "actions", action.id, created_at=365 + days)
            kept["actions"] = action.id
            run = kept["runs"] = new()
            await PostgresRuns(database, A, cipher).add(Run(run, "", "Late?", NOW))
            await set_age(database, "runs", run, created_at=1 + days)
            queued = kept["queued_questions"] = new()
            await PostgresQueue(database, A, cipher).add(Queued(queued, new(), "And then?"))
            await set_age(database, "queued_questions", queued, created_at=30 + days)
            await requests.record(B, A, "tasks", "answered", exchange)
            arrivals = PostgresArrivals(database, A, cipher)
            mail = Arrival("gmail", f"m{days}", "t", "mail", "Ravi", "Plan", "Hi", "", NOW)
            await arrivals.keep("gmail", News([mail], "1"), timedelta(minutes=1))
            trace = f"{new()}".replace("-", "")
            await PostgresRatings(database, A, cipher).rate(trace, "up", [])
            async with database.system_connection() as db:
                kept["ratings"] = str(await db.fetchval(
                    "select id from ratings where trace = $1", trace
                ))  # fmt: skip
                kept["chat_notes"] = str(await db.fetchval(
                    "insert into chat_notes (user_id, title, content) values ($1, '', '') "
                    "returning id", A,
                ))  # fmt: skip
                kept["arrivals"] = str(await db.fetchval(
                    "select id from arrivals where external_id = $1", f"m{days}"
                ))  # fmt: skip
            await set_age(database, "ratings", kept["ratings"], created_at=365 + days)
            await set_age(database, "chat_notes", kept["chat_notes"], updated_at=180 + days)
            await set_age(database, "arrivals", kept["arrivals"], created_at=30 + days)
            async with database.system_connection() as db:
                await db.execute(
                    "update access_log set at = now() - $2::interval where exchange = $1",
                    uuid.UUID(exchange),
                    timedelta(days=365 + days),
                )
        # Saving one deletes those that are too old, so this comes after both.
        await set_age(database, "exchanges", young["exchanges"], at=29.9)
        await set_age(database, "exchanges", old["exchanges"], at=30.1)
        await PostgresMemories(database, A, Embedder(), cipher).add(Memory("rule", "Be brief."))

        cleanup = Cleanup(database)
        found = await cleanup.report()
        assert set(found.values()) == {1} and await cleanup.report() == found
        assert await cleanup.delete() == found
        assert set((await cleanup.report()).values()) == {0}
        async with database.system_connection() as db:
            for table, row_id in young.items():
                assert [str(r["id"]) for r in await db.fetch(f"select id from {table}")] == [row_id]
            assert await db.fetchval("select count(*) from access_log") == 1
            assert await db.fetchval("select count(*) from memories") == 1
            left = await db.fetch("select job_id from job_messages")
            assert [str(row["job_id"]) for row in left] == [young["jobs"]]

    with_database(test)


@needs_server
def test_a_follow_up_that_runs_or_whose_chat_is_kept_stays():
    async def test(database):
        cipher = KEYS.of(A)
        chats, jobs = (
            PostgresConversations(database, A, cipher), PostgresJobs(database, A, cipher)
        )  # fmt: skip
        chat = new()
        await chats.append(chat, [SavedMessage("user", "Hi")])
        running, shown, never_started = [
            (await jobs.add([watch()], where))[0] for where in (None, chat, None)
        ]
        for job in (running, shown):
            await jobs.claim(job)
        await jobs.close(shown.id, "done", "Done")
        await set_age(database, "jobs", running.id, created_at=90)
        await set_age(database, "jobs", shown.id, created_at=90, finished_at=60)
        await set_age(database, "jobs", never_started.id, created_at=31)
        cleanup = Cleanup(database)
        assert (await cleanup.delete())["Follow-ups and their messages"] == 1
        assert {j.id for j in await jobs.recent()} == {running.id, shown.id}
        # The chat goes, and its follow-up with it at once.
        await set_age(database, "conversations", chat, updated_at=31)
        report = await cleanup.report()
        assert (report["Chats"], report["Follow-ups and their messages"]) == (1, 1)
        assert await cleanup.delete() == report
        assert [j.id for j in await jobs.recent()] == [running.id]

    with_database(test)


class Told:
    def __init__(self):
        self.news = []

    def changed(self, user_id, topic):
        self.news.append((user_id, topic))

    def take(self):
        news, self.news = self.news, []
        return news


@needs_server
def test_the_pages_are_told_of_changes_and_never_because_something_was_read():
    async def test(database):
        live, cipher = Told(), KEYS.of(A)
        chats = PostgresConversations(database, A, cipher, live)
        memories = PostgresMemories(database, A, Embedder(), cipher, live)
        actions = PostgresActions(database, A, live)
        changes = PostgresChanges(database, A, cipher, live)
        jobs = PostgresJobs(database, A, cipher, live)
        requests = PostgresRequests(database, KEYS, live)
        chat, request = new(), new()

        async def tells(topic, work, times=1):
            result = await work
            assert live.take() == [(A, topic)] * times
            return result

        await tells("chats", chats.append(chat, [SavedMessage("user", "Hi")]))
        await tells("chats", chats.rename(chat, "Plan"))
        rule = await tells("memories", memories.add(Memory("rule", "Be brief.")))
        await tells("memories", memories.update(rule))
        await tells("memories", memories.switch(rule.id, False))
        (action,) = await tells("actions", actions.add([suggestion("T-1")]))
        await tells("actions", actions.claim([action.id]))
        await tells("actions", actions.finish(action.id, Outcome("done", "Done")))
        await tells("actions", actions.dismiss([action.id]))
        (change,) = await tells("actions", changes.add([CARD]))
        await tells("actions", changes.reword(change.id, "Hello"))
        await tells("actions", changes.claim([change.id]))
        await tells("actions", changes.finish(change.id, Outcome("done", "Done")))
        (job,) = await tells("jobs", jobs.add([watch()], chat))
        await tells("jobs", jobs.claim(job))
        await tells("jobs", jobs.change(job.id, job.details))
        await tells("jobs", jobs.note(job.id, "Waiting for Ravi"))
        await tells("jobs", jobs.note(job.id, "Waiting for Ravi"), times=0)  # nothing new
        await tells("jobs", jobs.checked(job.id, NOW, NOW + timedelta(minutes=1)), times=0)
        await tells("jobs", jobs.checked(job.id, NOW, NOW + timedelta(minutes=15)))
        await tells("jobs", jobs.ran(job.id, "So far"))
        await tells("jobs", jobs.close(job.id, "done", "Done"))
        await tells("jobs", jobs.close(job.id, "done", "Done"), times=0)  # it was over already
        await tells("jobs", jobs.seen([job.id]))

        queue, (one, two) = PostgresQueue(database, A, cipher, live), (new(), new())
        await tells("queue", queue.add(Queued(one, chat, "And then?")))
        await tells("queue", queue.add(Queued(one, chat, "And then?")), times=0)  # it is there
        await tells("queue", queue.reword(Queued(one, chat, "And now?")))
        await tells("queue", queue.put_first(chat, one))
        await tells("queue", queue.take(chat, one))
        await tells("queue", queue.take(chat, one), times=0)
        await tells("queue", queue.add(Queued(two, chat, "Also")))
        await tells("queue", queue.remove(chat, two))

        # Whoever is asked hears of it, whoever did it.
        await tells("requests", requests.save_sharing(A, RequestType.TASK_STATUS, Sharing.ASK))
        asked = request, B, A, [RequestType.TASK_STATUS], "Late?"
        await tells("requests", requests.create(*asked))
        await tells("requests", requests.create(*asked), times=0)  # it is there already
        later = NOW + timedelta(days=5)
        await tells("requests", requests.extend(B, request, later))
        await tells("requests", requests.extend(B, request, later), times=0)  # it is that already
        await tells("requests", requests.save_draft(request, "No", ""))
        await tells("requests", requests.tell(A, request, [Line("owner", "Look")], "No"))
        await tells("requests", requests.save_draft(request, "No", "", "I looked"))
        await tells("requests", requests.redraft(A, request))
        await tells("requests", requests.withdraw(A, request), times=0)  # it is not theirs
        await tells("requests", requests.withdraw(B, request))
        assert (await requests.get(request)).status == "withdrawn"
        await tells("requests", requests.record(B, A, "tasks", "answered", request))

        for read in (
            queue.waiting(chat),
            chats.all(), chats.messages(chat), memories.all(), memories.recall("Hi"),
            actions.recent(), actions.get([action.id]), changes.recent(), changes.get([change.id]),
            jobs.recent(), jobs.running(), jobs.get([job.id]),
            requests.waiting(A), requests.drafting(), requests.log_about(A), requests.sharing(A),
            requests.save_profile(A, "Asha", "Lead", []),  # done by the page's own reading
        ):  # fmt: skip
            await read
            assert live.take() == []

    with_database(test)
