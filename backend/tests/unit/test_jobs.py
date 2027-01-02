"""What a job sends, when, and what it makes of the replies. The clock is made up."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from assistant.application.ports.jobs import ChatMessage, RecordState, Refused
from assistant.application.use_cases.ask_agent import AskAgent
from assistant.application.use_cases.manage_jobs import ManageJobs
from assistant.application.use_cases.run_jobs import RunJobs
from assistant.container import build_container
from assistant.domain.entities.answer import Answer
from assistant.domain.entities.job import (
    Ask,
    Chain,
    Colleague,
    Job,
    JobMessage,
    Notice,
    Person,
    Recipient,
    Reminder,
    Schedule,
    Target,
    Watch,
)
from assistant.domain.errors import DomainError
from assistant.domain.policies.jobs import WAIT_HOURS, again, check, next_run, next_sending_time
from assistant.interfaces.http.app import create_app
from tests.unit.test_app import TUNNEL, empty_settings

ZONE = ZoneInfo("Asia/Kolkata")
RAVI, MEENA = Person("Ravi Kumar", "19:ravi"), Person("Meena Iyer", "19:meena")
CHAT = "6f1c2f9e-3f1b-4c55-9c57-0d6a7f0a1b2c"


def at(day, hour=0, minute=0):
    return datetime(2027, 1, day, hour, minute, tzinfo=ZONE)  # the 4th is a Monday


START = at(4, 10)
FAR_AWAY = at(25)


class FakeJobs:
    configured = True

    def __init__(self, clock):
        self.kept = {}
        self.clock = clock
        self.offline = False

    async def add(self, jobs, conversation_id):
        added = [
            replace(j, id=f"00000000-0000-4000-9000-{len(self.kept) + i:012}",
                    conversation_id=conversation_id or "")
            for i, j in enumerate(jobs)
        ]  # fmt: skip
        self.kept |= {j.id: j for j in added}
        return added

    async def recent(self):
        return list(self.kept.values())

    async def running(self):
        return [j for j in self.kept.values() if j.status == "running"]

    async def get(self, ids):
        if self.offline:
            raise DomainError("No database.")
        return [self.kept[i] for i in ids if i in self.kept]

    def _change(self, job_id, was, /, **values):
        job = self.kept[job_id]
        if job.status == was:
            self.kept[job_id] = replace(job, **values)
        return job.status == was

    async def claim(self, job):
        now = self.clock.now
        return self._change(
            job.id, "waiting", status="running", details=job.details, decided_at=now
        )

    async def change(self, job_id, details):
        return self._change(job_id, "running", details=details)

    async def release(self, job_id):
        self._change(job_id, "running", status="waiting", decided_at=None)

    async def close(self, job_id, status, result=""):
        was = "waiting" if status == "dismissed" else "running"
        unseen = status in ("done", "failed")
        return self._change(job_id, was, status=status, result=result, unseen=unseen)

    async def note(self, job_id, progress):
        self._change(job_id, "running", progress=progress)

    async def show(self, job_id, steps):
        self._change(job_id, "running", steps=steps)

    async def checked(self, job_id, at, next_at):
        self._change(job_id, "running", checked_at=at, next_at=next_at)

    async def ran(self, job_id, result):
        self._change(job_id, "running", result=result, unseen=True)

    async def looked(self, job_id, at, told):
        return self._change(job_id, "running", looked_at=at, told=told, misses=0)

    async def missed(self, job_id):
        misses = self.kept[job_id].misses + 1
        self._change(job_id, "running", misses=misses)
        return misses

    async def seen(self, ids):
        self.kept |= {i: replace(self.kept[i], unseen=False) for i in ids}

    async def claim_message(self, job_id, person, step, text, at):
        job = self.kept[job_id]
        if any((m.chat_id, m.step) == (person.chat_id, step) for m in job.messages
               if m.state != "received"):  # fmt: skip
            return False
        new = JobMessage(person.chat_id, person.name, text, "sending", at, step)
        return self._change(job_id, "running", messages=[*job.messages, new])

    async def settle_message(self, job_id, person, step, state, note=""):
        def settled(m):
            same = (m.chat_id, m.step, m.state) == (person.chat_id, step, "sending")
            return replace(m, state=state, note=note) if same else m

        job = self.kept[job_id]
        self.kept[job_id] = replace(job, messages=[settled(m) for m in job.messages])

    async def add_replies(self, job_id, person, replies):
        job = self.kept[job_id]
        known = {(m.text, m.at) for m in job.messages}
        new = [
            JobMessage(person.chat_id, person.name, r.text, "received", r.at)
            for r in replies
            if (r.text, r.at) not in known
        ]
        self.kept[job_id] = replace(job, messages=[*job.messages, *new])


class FakeTeams:
    """Chats that people write in at given moments."""

    def __init__(self, clock, *replies):
        self.clock = clock
        self.replies = replies  # (person, moment, text)
        self.sent = []  # (moment, name, text)
        self.fails = {}  # chat -> what happens instead of a normal sending
        self.offline = False
        self.opened = 0

    @asynccontextmanager
    async def open(self):
        self.opened += 1
        if self.offline:
            raise ConnectionError("no network")
        yield self

    async def send(self, chat_id, text):
        fails = self.fails.get(chat_id, "")
        if fails == "refused":
            raise Refused("You are blocked.")
        if fails != "lost before":
            self.sent.append((self.clock.now, chat_id, text))
        if fails == "crash":
            raise asyncio.CancelledError
        if fails:
            raise ConnectionError("connection lost")

    async def messages(self, chat_id, since):
        mine = [
            ChatMessage(f"m{i}", True, f"{text}\u00a0", moment)
            for i, (moment, chat, text) in enumerate(self.sent)
            if chat == chat_id
        ]
        theirs = [
            ChatMessage(f"r{i}", False, text, moment)
            for i, (person, moment, text) in enumerate(self.replies)
            if person.chat_id == chat_id and moment <= self.clock.now
        ]
        found = [m for m in mine + theirs if m.at >= since]
        return sorted(found, key=lambda m: m.at)


class FakeRecords:
    def __init__(self, clock, *changes):
        self.clock = clock
        self.changes = changes  # (moment, state)
        self.reads = 0
        self.offline = False

    async def state(self, watch):
        self.reads += 1
        if self.offline:
            raise ConnectionError("no network")
        return RecordState([s for moment, s in self.changes if moment <= self.clock.now][-1:])


class FakeChats:
    configured = True

    def __init__(self):
        self.saved = []

    async def append(self, conversation_id, messages):
        self.saved.append((conversation_id, messages[0].role, messages[0].content))


class FakeScheduler:
    def __init__(self):
        self.started, self.cancelled, self.broken = [], [], False
        self.woken = []

    async def wake(self, job):
        self.woken.append(job.id)

    def require_ready(self):
        pass

    async def start(self, job):
        if self.broken:
            raise ConnectionError("no server")
        self.started.append(job.id)

    async def cancel(self, job):
        self.cancelled.append(job.id)


class World:
    """Runs one job through made-up time, the way the scheduler would."""

    def __init__(self, *replies, records=()):
        self.now = START
        self.store = FakeJobs(self)
        self.teams = FakeTeams(self, *replies)
        self.records = FakeRecords(self, *records)
        self.chats = FakeChats()
        self.asked = []
        self.scheduler = FakeScheduler()
        self.manage = ManageJobs(self.store, self.scheduler, lambda: self.now)
        self.jobs = RunJobs(
            self.store, self.teams, self.records, self.summarise, self.ask, self.chats, ZONE
        )
        self.next_at = START

    async def summarise(self, job):
        return "Summary: " + ", ".join(m.text for m in job.messages if m.state == "received")

    async def ask(self, question, history, conversation_id, can_act):
        self.asked.append((question, history, conversation_id, can_act))
        if question == "break":
            raise DomainError("No connection.")
        return Answer("8 tasks are overdue.")

    async def start(self, details):
        (job,) = await self.store.add([Job("Ask about it", details)], CHAT)
        await self.manage.confirm(job.id)
        self.id = job.id
        return job

    async def run(self, until=FAR_AWAY):
        """Steps up to a moment. While the app is off, nobody calls this."""
        while self.next_at and self.next_at < until:
            self.now = max(self.now, self.next_at)
            self.next_at = await self.jobs.step(self.id, self.now)
            assert self.next_at is None or self.next_at > self.now
        self.now = max(self.now, until)
        return self.job

    @property
    def job(self):
        return self.store.kept[self.id]

    @property
    def sent(self):
        return [(moment, chat, text) for moment, chat, text in self.teams.sent]


def question(**changes):
    values = {
        "people": [RAVI, MEENA],
        "message": "How far is the login page?",
        "reminders": [Reminder(at(5, 11), "Any news?")],
        "deadline": at(8, 17),
    }
    return Ask(**{**values, **changes})


def test_only_those_who_stay_silent_are_reminded_and_the_result_goes_to_the_chat():
    async def test():
        world = World((RAVI, at(4, 15), "Hi"), (RAVI, at(4, 15, 2), "Done by Friday"))
        await world.start(question())
        await world.run(at(5))
        assert world.job.progress == "1 of 2 replied, next reminder Tue 5 Jan 11:00"
        assert world.job.checked_at < at(5) <= world.job.next_at
        await world.run()
        assert world.sent == [
            (START, "19:ravi", "How far is the login page?"),
            (START, "19:meena", "How far is the login page?"),
            (at(5, 11), "19:meena", "Any news?"),
        ]
        assert world.job.status == "done"
        assert world.job.unseen
        assert world.job.result == "Summary: Hi, Done by Friday"
        ((chat, role, text),) = world.chats.saved
        assert (chat, role) == (CHAT, "assistant")
        assert "Done by Friday" in text

    asyncio.run(test())


def test_it_ends_early_once_everyone_has_replied_and_gone_quiet():
    async def test():
        hi, ok = (RAVI, at(4, 11), "Hi"), (MEENA, at(4, 11), "ok")
        world = World(hi, ok, (RAVI, at(4, 11, 6), "Fri"))
        await world.start(question())
        await world.run()
        assert world.job.result == "Summary: Hi, ok, Fri"
        assert at(4, 11, 10) < world.now  # not at the first "Hi"
        assert len(world.sent) == 2

    asyncio.run(test())


def test_a_reply_just_before_the_reminder_stops_it():
    async def test():
        world = World((RAVI, at(5, 10, 59), "Sorry, tomorrow"), (MEENA, at(4, 12), "Done"))
        await world.start(question())
        await world.run()
        assert len(world.sent) == 2

    asyncio.run(test())


def test_nobody_replies():
    async def test():
        world = World()
        await world.start(question())
        await world.run()
        assert world.job.status == "done"
        assert "**Ravi Kumar** did not reply" in world.job.result
        assert len(world.sent) == 4

    asyncio.run(test())


def test_asking_again_goes_only_to_those_who_stayed_silent_and_waits_for_a_click():
    async def test():
        world = World((RAVI, at(4, 12), "Done"))
        await world.start(question())
        await world.run()
        sent = len(world.sent)
        new = await world.manage.again(world.id)
        assert (new.status, new.conversation_id, new.details.people) == ("waiting", CHAT, [MEENA])
        assert new.details.reminders == [] and new.details.deadline > world.now
        assert not world.job.unseen and len(world.sent) == sent
        world.now += timedelta(minutes=5)
        assert (await world.manage.again(world.id)).id == new.id  # not a second card
        assert (await world.manage.confirm(new.id)).status == "running"

    asyncio.run(test())


@pytest.mark.parametrize(
    ("kind", "status", "fine"),
    [
        (Colleague("Ravi", "u1", "How far?", [], START), "failed", True),
        (Chain("How far?", [Target("Ravi", "u1", [])], START, hours=3), "failed", True),
        (Notice("Read this", [Recipient("Ravi", "u1")], START), "failed", True),
        (Colleague("Ravi", "u1", "How far?", [], START), "done", False),
        (Chain("How far?", [Target("Ravi", "u1", [])], START), "cancelled", False),
        (Schedule("How far?", ["mon"], "10:00"), "failed", False),
    ],
)
def test_only_a_question_without_an_answer_can_be_asked_again(kind, status, fine):
    old = Job("Ask Ravi", kind, status=status)
    if not fine:
        with pytest.raises(DomainError):
            again(old, START)
        return
    new = again(old, START)
    assert (new.title, new.status, new.result) == ("Ask Ravi", "waiting", "")
    assert new.details.hours == (kind.hours or WAIT_HOURS)
    check(new.details, START)


def test_cancelling_stops_everything():
    async def test():
        world = World()
        await world.start(question())
        await world.run(at(5, 10))
        job = await world.manage.cancel(world.id)
        assert (job.status, world.scheduler.cancelled) == ("cancelled", [world.id])
        await world.run()
        assert len(world.sent) == 2
        assert world.chats.saved == []

    asyncio.run(test())


@pytest.mark.parametrize(
    ("back_at", "reminded_at"),
    [
        (at(5, 21), at(6, 9)),  # at night: the next morning
        (at(10, 12), at(11, 9)),  # on a Sunday: on Monday
        (at(6, 14), at(6, 14)),  # in the day: at once
    ],
)
def test_a_reminder_missed_while_the_computer_was_off_waits_for_the_day(back_at, reminded_at):
    async def test():
        world = World()
        await world.start(question(people=[RAVI], deadline=at(14, 17)))
        await world.run(at(5, 10))
        world.now = back_at
        await world.run()
        assert [moment for moment, *_ in world.sent] == [START, reminded_at]

    asyncio.run(test())


def test_two_missed_reminders_become_one_and_none_comes_after_the_deadline():
    async def test(back_at, expected):
        world = World()
        both = [Reminder(at(5, 11), "First"), Reminder(at(6, 11), "Second")]
        await world.start(question(people=[RAVI], reminders=both))
        await world.run(at(5, 10))
        world.now = back_at
        await world.run()
        assert [text for *_, text in world.sent][1:] == expected
        assert world.job.status == "done"

    asyncio.run(test(at(7, 12), ["Second"]))
    asyncio.run(test(at(9, 12), []))


@pytest.mark.parametrize(
    ("fails", "state"),
    [("lost after", "sent"), ("lost before", "unknown"), ("refused", "failed")],
)
def test_a_message_is_never_sent_again(fails, state):
    async def test():
        world = World()
        world.teams.fails["19:ravi"] = fails
        await world.start(question(people=[RAVI], reminders=[]))
        await world.run()
        (message,) = world.job.messages
        assert message.state == state
        assert len(world.sent) == (state == "sent")
        assert bool(message.note) == (state != "sent")
        assert world.job.status == ("failed" if state == "failed" else "done")

    asyncio.run(test())


def test_after_a_crash_while_sending_it_looks_in_the_chat():
    async def test():
        world = World()
        world.teams.fails["19:ravi"] = "crash"
        await world.start(question())
        with pytest.raises(asyncio.CancelledError):
            await world.run()
        assert [m.state for m in world.job.messages] == ["sending"]
        world.teams.fails.clear()
        world.now += timedelta(minutes=3)
        await world.run(at(4, 11))
        assert [m.state for m in world.job.messages] == ["sent", "sent"]
        assert [chat for _, chat, _ in world.sent] == ["19:ravi", "19:meena"]

    asyncio.run(test())


def test_nobody_is_reminded_of_a_question_they_may_not_have_got():
    async def test():
        world = World()
        world.teams.fails["19:ravi"] = "lost before"
        await world.start(question())
        await world.run()
        assert [chat for _, chat, _ in world.sent] == ["19:meena", "19:meena"]

    asyncio.run(test())


def test_a_question_confirmed_long_ago_is_not_sent():
    async def test():
        world = World()
        await world.start(question())
        world.now = at(4, 12)  # the app was closed right after the confirmation
        await world.run()
        assert world.sent == []
        assert world.job.status == "failed"
        assert "approval expired" in world.job.result

    asyncio.run(test())


def test_an_outage_is_shown_and_survived():
    async def test():
        world = World((RAVI, at(5, 9), "Done"))
        await world.start(question(people=[RAVI], reminders=[]))
        await world.run(at(4, 11))
        world.teams.offline = True
        await world.run(at(4, 13))
        assert "problem with Teams. no network" in world.job.progress
        world.teams.offline = False
        await world.run()
        assert world.job.result == "Summary: Done"

        world = World()
        world.teams.offline = True
        await world.start(question())
        await world.run()
        assert (world.job.status, world.sent) == ("failed", [])
        assert world.now >= START and "Nothing was sent" in world.job.result

        world = World()
        await world.start(question(reminders=[]))
        await world.run(at(8, 16))
        world.teams.offline = True
        await world.run()
        assert "could not be read: no network" in world.job.result

    asyncio.run(test())


def test_an_unusable_model_still_gives_the_replies():
    async def test():
        world = World((RAVI, at(4, 11), "Friday"))

        async def broken(job):
            raise ConnectionError("no model")

        world.jobs._summarise = broken
        await world.start(question(people=[RAVI]))
        await world.run()
        assert world.job.result == "- **Ravi Kumar** replied: Friday"

    asyncio.run(test())


WATCH = Watch(
    "Task", "TASK-1", "Login", "Ravi", "Working", ["Pending Review"], until=at(8, 17)
)  # fmt: skip


def test_a_watch_tells_when_the_state_is_right():
    async def test():
        world = World(records=[(START, "Working"), (at(5, 12), "Pending Review")])
        await world.start(WATCH)
        await world.run(at(5, 12))
        assert world.job.progress == "Still in Working"
        assert (world.job.checked_at, world.job.next_at) == (at(5, 11, 45), at(5, 12))
        await world.run()
        assert world.job.result == "TASK-1 (Login) is now in **Pending Review**."
        assert world.teams.opened == 0

    asyncio.run(test())


def test_a_watch_says_so_if_it_never_happens():
    async def test():
        world = World(records=[(START, "Working")])
        await world.start(WATCH)
        await world.run()
        assert world.job.result.startswith("Did not reach Pending Review: TASK-1")

    asyncio.run(test())


def test_a_watch_for_any_change_and_one_that_looks_once():
    async def test():
        world = World(records=[(START, "Working"), (at(4, 12), "Pause")])
        await world.start(replace(WATCH, targets=[]))
        await world.run()
        assert "**Pause**" in world.job.result

        for state, verdict in (("Working", "Did not reach"), ("Pending Review", "Reached")):
            world = World(records=[(START, state)])
            await world.start(replace(WATCH, only_at_end=True))
            await world.run()
            assert world.records.reads == 1
            assert world.job.result.startswith(verdict)

        world = World(records=[(START, "Working")])
        world.records.offline = True
        await world.start(WATCH)
        await world.run()
        assert (world.job.status, world.job.unseen) == ("failed", True)

    asyncio.run(test())


def test_a_schedule_asks_afresh_and_goes_on_after_a_failure():
    async def test():
        world = World()
        await world.start(Schedule("What is overdue?", ["mon"], "10:00"))
        await world.jobs.run_schedule(world.id, START)
        assert world.asked == [("What is overdue?", [], CHAT, True)]
        assert (world.job.status, world.job.result) == ("running", "8 tasks are overdue.")
        assert world.job.unseen and world.job.progress == "Last run: Mon 4 Jan 10:00"
        await world.manage.cancel(world.id)
        await world.jobs.run_schedule(world.id, START)
        assert len(world.asked) == 1

        world = World()
        await world.start(Schedule("break", ["mon"], "10:00"))
        await world.jobs.run_schedule(world.id, START)
        assert "failed: No connection." in world.job.result
        assert world.job.status == "running"

    asyncio.run(test())


@pytest.mark.parametrize(
    ("days", "now", "expected"),
    [
        (["mon"], at(4, 9), at(4, 10)),
        (["mon"], at(4, 10), at(11, 10)),  # it runs right now, so the next is in a week
        (["mon", "thu"], at(4, 12), at(7, 10)),
        (["sun"], at(4, 12), at(10, 10)),
        (["sat", "mon"], at(9, 11), at(11, 10)),
    ],
)
def test_when_a_weekly_job_runs_next(days, now, expected):
    assert next_run(Schedule("What is overdue?", days, "10:00"), now) == expected


def test_confirming_checks_everything_again():
    async def test():
        world = World()
        (job,) = await world.store.add([Job("Ask", question())], CHAT)
        with pytest.raises(DomainError, match="Select at least one person"):
            await world.manage.confirm(job.id, [])
        world.scheduler.broken = True
        with pytest.raises(DomainError, match="Couldn't start this"):
            await world.manage.confirm(job.id)
        assert world.store.kept[job.id].status == "waiting"
        world.scheduler.broken = False
        confirmed = await world.manage.confirm(job.id, ["19:meena", "19:stranger"])
        assert confirmed.details.people == [MEENA]
        await world.manage.confirm(job.id)
        assert world.scheduler.started == [job.id]
        assert (await world.manage.dismiss(job.id)).status == "running"

        (late,) = await world.store.add([Job("Ask", question())], CHAT)
        world.now = at(5, 12)
        with pytest.raises(DomainError, match="reminder"):
            await world.manage.confirm(late.id)

        many = await world.store.add([Job("Watch", WATCH)] * 20, CHAT)
        for job in many[:19]:
            await world.manage.confirm(job.id)
        with pytest.raises(DomainError, match="follow-ups running"):
            await world.manage.confirm(many[19].id)

    asyncio.run(test())


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"people": [RAVI] * 11}, "10 people"),
        ({"message": "Hi @[Everyone](everyone)"}, "mentions"),
        ({"message": " "}, "empty"),
        ({"deadline": at(20)}, "14 days"),
        ({"deadline": at(4, 9)}, "in the future"),
        ({"deadline": at(5, 10)}, "before the deadline"),
        ({"reminders": [Reminder(at(5, 20), "x")]}, "9:00 to 19:00"),
        ({"reminders": [Reminder(at(4, 10, 30), "x")]}, "one hour"),
        ({"reminders": [Reminder(at(d, 11), "x") for d in (5, 6, 7)]}, "At most 2"),
    ],
)
def test_limits(changes, problem):
    with pytest.raises(DomainError, match=problem):
        check(question(**changes), START)


def test_sending_hours_and_wording():
    assert next_sending_time(at(9, 18, 59)) == at(9, 18, 59)
    assert next_sending_time(at(9, 19)) == at(11, 9)  # Saturday evening
    assert next_sending_time(at(10, 12)) == at(11, 9)
    assert next_sending_time(at(5, 3)) == at(5, 9)


class PreparingAgent:
    async def ask(self, question, history, can_teach, can_act, can_follow_up, *others):
        return Answer("On the card.", jobs=[Job("Watch", WATCH)] if can_follow_up else [])

    async def stream(self, *arguments):
        yield await self.ask(*arguments)


def test_the_page_can_start_and_stop_a_job_but_a_tunnel_cannot(tmp_path):
    world = World()
    container = replace(
        build_container(empty_settings(tmp_path)),
        ask_agent=AskAgent(PreparingAgent(), jobs=world.store),
        jobs=world.store,
        manage_jobs=world.manage,
    )
    api = TestClient(
        create_app(container), base_url="http://localhost", client=("127.0.0.1", 5000)
    )
    body = {"question": "Tell me when it is done", "conversation_id": CHAT}
    assert api.post("/api/ask", json=body, headers=TUNNEL).json()["jobs"] == []
    (job,) = api.post("/api/ask/stream", json=body).json()["jobs"]
    assert (job["kind"], job["status"]) == ("watch", "waiting")
    assert job["details"]["until"] == "2027-01-08T17:00:00+05:30"
    assert job["conversation_id"] == CHAT

    path = f"/api/jobs/{job['id']}"
    for call in ("confirm", "cancel", "dismiss"):
        assert api.post(f"{path}/{call}", json={}, headers=TUNNEL).status_code == 403
    assert api.get("/api/jobs", headers=TUNNEL).status_code == 403
    assert api.post(f"{path}/confirm", json={}).json()["status"] == "running"
    assert api.get("/api/jobs").json()["items"][0]["kind"] == "watch"
    weekly = Job("Every Monday", Schedule("Overdue?", ["mon"], "10:00"), status="running", id="s")
    world.store.kept["s"] = weekly
    shown = api.get("/api/jobs").json()["items"][1]
    assert datetime.fromisoformat(shown["next_at"]) > datetime.now(ZONE)
    assert "T10:00:00" in shown["next_at"]

    assert shown["temporal"] == ""  # Temporal's own page does not run
    container.scheduler.ui = "http://127.0.0.1:1"
    watch, monday = (j["temporal"] for j in api.get("/api/jobs").json()["items"])
    assert watch == f"/api/temporal/namespaces/default/workflows/job-{job['id']}"
    assert monday == "/api/temporal/namespaces/default/schedules/job-s"
    assert api.post(f"{path}/cancel").json()["status"] == "cancelled"
    assert api.post("/api/jobs/seen", json={"ids": [job["id"]]}).status_code == 204


def test_without_a_database_nothing_can_be_followed_up(tmp_path):
    container = build_container(empty_settings(tmp_path))
    container = replace(container, ask_agent=AskAgent(PreparingAgent(), jobs=container.jobs))
    with TestClient(
        create_app(container), base_url="http://localhost", client=("127.0.0.1", 5000)
    ) as api:
        assert api.get("/api/jobs").json()["configured"] is False
        assert api.post("/api/ask", json={"question": "Watch it"}).json()["jobs"] == []
