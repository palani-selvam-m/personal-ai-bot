"""Requests that are checked again and again: when, and what the user hears. No AI is asked."""

import asyncio
from datetime import datetime
from itertools import islice

import pytest

from assistant.application.use_cases.manage_jobs import Timing
from assistant.application.use_cases.run_jobs import RunJobs, _shortened
from assistant.domain.entities.answer import Answer
from assistant.domain.entities.job import Job, Poll
from assistant.domain.errors import DomainError
from assistant.domain.policies.cron import Cron
from assistant.domain.policies.jobs import MAX_TOLD, check, spoken_timing, upcoming
from tests.unit.test_jobs import CHAT, START, ZONE, World, at

TONIGHT = at(4, 23, 59)
WISHES = Poll("Did anyone in .NET Team wish me a happy birthday?", every=60, until=TONIGHT)


class Checking(World):
    """`finds` are (moment, text): from then on the assistant finds it at every check."""

    def __init__(self, *finds):
        super().__init__()
        self.finds, self.judged, self.problem, self.failed = finds, [], None, []
        self.jobs = RunJobs(
            self.store, self.teams, self.records, self.summarise, self.ask, self.chats, ZONE,
            news=self.news,
        )  # fmt: skip

    async def ask(self, question, history, conversation_id, can_act):
        self.asked.append((self.now, question, conversation_id, can_act))
        if self.problem:
            raise self.problem
        found = [text for moment, text in self.finds if moment <= self.now]
        return Answer(
            "\n".join(found) or "Nothing.",
            tools_used=[] if self.failed else ["teams_get_messages"],
            warnings=[f"Could not reach {name}." for name in self.failed],
            failed=self.failed,
        )

    async def news(self, request, told, found):
        self.judged.append(request)
        return "\n".join(x for x in found.splitlines() if x != "Nothing." and x not in told)

    @property
    def said(self):
        return [text for _, _, text in self.chats.saved]


def test_wishes_are_told_once_each_until_tonight():
    async def test():
        world = Checking((at(4, 11, 42), "Meena: HBD"), (at(4, 15, 5), "Ravi: Happy birthday"))
        await world.start(WISHES)
        await world.run(at(4, 12, 30))
        assert [moment for moment, *_ in world.asked] == [at(4, 10), at(4, 11), at(4, 12)]
        assert (world.job.result, world.job.unseen) == ("Meena: HBD", True)
        assert world.job.progress == "Mon 4 Jan 12:00: New results"
        await world.run(at(4, 14, 30))
        assert world.job.progress == "Mon 4 Jan 14:00: No updates"
        await world.run()
        assert world.asked[-1][0] == TONIGHT  # one last look at the very end
        assert len(world.asked) == 15
        first, second, last = world.said
        assert "Meena: HBD" in first
        assert "Ravi" in second and "Meena" not in second
        assert "Final check" in last and "Meena" in last and "Ravi" in last
        assert world.job.status == "done"

        _, question, conversation, can_act = world.asked[1]
        assert WISHES.question in question and "The last check was Mon 4 Jan 10:00" in question
        assert (conversation, can_act) == (None, False)  # neither chat nor cards fill up
        assert set(world.judged) == {WISHES.question}

    asyncio.run(test())


def test_nothing_found_is_said_only_at_the_end():
    async def test():
        world = Checking()
        await world.start(WISHES)
        await world.run()
        (text,) = world.said
        assert "No results found." in text

    asyncio.run(test())


def test_the_first_find_can_end_it():
    async def test():
        world = Checking((at(4, 11, 42), "Omar mailed the invoice"))
        await world.start(Poll("Has Omar mailed?", every=40, until=TONIGHT, report="once"))
        await world.run()
        assert [moment for moment, *_ in world.asked][-1] == at(4, 12)
        assert (world.job.status, world.job.result) == ("done", "Omar mailed the invoice")
        assert len(world.said) == 1

    asyncio.run(test())


def test_a_report_comes_every_time_and_can_prepare_approvals():
    async def test():
        world = Checking((at(1), "8 overdue"))
        weekly = Poll("What is overdue?", cron=["0 10 * * 1"], report="always")
        await world.start(weekly)
        await world.run(at(19))
        assert [moment for moment, *_ in world.asked] == [at(11, 10), at(18, 10)]
        assert world.asked[0][1:] == ("What is overdue?", None, True)
        assert len(world.said) == 2 and not world.judged
        assert world.job.status == "running"

    asyncio.run(test())


def test_something_can_be_done_once_later():
    async def test():
        world = Checking()
        await world.start(Poll("Any reply?", until=at(5, 9)))
        await world.run()
        assert [moment for moment, *_ in world.asked] == [at(5, 9)]
        assert world.job.result == "Final check complete. No results found."

    asyncio.run(test())


def test_not_being_able_to_look_is_never_nothing_found():
    async def test():
        world = Checking((at(4, 14, 30), "Meena: HBD"))
        await world.start(WISHES)
        world.failed = ["teams"]
        await world.run(at(4, 11, 30))
        assert world.job.progress == "Mon 4 Jan 11:00: Check failed. Could not reach teams."
        assert (world.said, world.job.looked_at) == ([], None)
        await world.run(at(4, 13, 30))
        (told,) = world.said  # after the third, and not after each
        assert "3 checks failed: Could not reach teams." in told and "keep trying" in told
        world.failed = []
        await world.run(at(4, 15, 30))
        assert world.job.misses == 0 and "Meena" in world.said[-1]
        world.problem = DomainError("The AI is busy.")
        await world.run()
        assert world.job.status == "failed"
        assert "The last check failed: The AI is busy." in world.job.result
        assert "Meena" in world.job.result

    asyncio.run(test())


def test_a_check_is_not_repeated_and_a_stopped_job_stays_silent():
    async def test():
        world = Checking((at(1), "Meena: HBD"))
        await world.start(WISHES)
        world.next_at = await world.jobs.step(world.id, START)
        assert await world.jobs.step(world.id, at(4, 10, 20)) == at(4, 11)  # woken for nothing
        assert len(world.asked) == 1
        world.next_at = await world.jobs.step(world.id, at(4, 14, 5))  # the app was off
        assert world.next_at == at(4, 15, 5)
        assert len(world.asked) == 2

        async def stopped(*_):
            await world.manage.cancel(world.id)
            return "Ravi: Happy birthday"

        world.jobs._news = stopped
        assert await world.jobs.step(world.id, world.next_at) is None
        assert len(world.said) == 1
        assert world.job.status == "cancelled"

        # A fixed time missed by half a day is left out.
        world = Checking()
        await world.start(Poll("Any mail?", cron=["0 9 * * *"]))
        assert await world.jobs.step(world.id, START) == at(5, 9)
        assert await world.jobs.step(world.id, at(5, 22)) == at(6, 9)
        assert world.asked == []

    asyncio.run(test())


def test_what_was_told_does_not_grow_forever():
    finds = [f"**Mon 4 Jan {hour}:00**\n" + "x" * 900 for hour in range(10, 60)]
    kept = _shortened("\n\n".join(finds)).split("\n\n")
    assert kept == finds[-len(kept) :]  # whole finds, and the latest
    assert MAX_TOLD - 1000 < len("\n\n".join(kept)) <= MAX_TOLD
    assert _shortened("short") == "short"
    assert len(_shortened("x" * 30_000)) == MAX_TOLD


def test_the_user_can_choose_any_other_timing_on_the_card():
    async def test():
        world = Checking()
        (job,) = await world.store.add([_job(WISHES)], CHAT)
        with pytest.raises(DomainError, match="15 minutes"):
            await world.manage.confirm(job.id, timing=Timing(5, [], TONIGHT))
        with pytest.raises(DomainError, match="when it ends"):
            await world.manage.confirm(job.id, timing=Timing(0, ["*/20 * * * *"], None))
        started = await world.manage.confirm(job.id, timing=Timing(0, ["*/20 9-18 * * *"], at(6)))
        assert started.details.cron == ["*/20 9-18 * * *"]
        assert (started.details.every, started.details.until) == (0, at(6))
        assert started.details.question == WISHES.question

    asyncio.run(test())


def _job(poll):
    return Job("Birthday wishes", poll)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0 9-11 * * 1-5", [at(4, 11), at(5, 9), at(5, 10)]),
        ("*/40 * * * *", [at(4, 10, 40), at(4, 11), at(4, 11, 40)]),
        ("30 8,17 * * *", [at(4, 17, 30), at(5, 8, 30), at(5, 17, 30)]),
        ("0 10 * * sat,7", [at(9, 10), at(10, 10), at(16, 10)]),
        ("0 9 6 1 *", [at(6, 9)]),
        ("0 9 6 * tue", [at(5, 9), at(6, 9), at(12, 9)]),  # as in cron: either of them
        ("0 9-17/4 5 jan *", [at(5, 9), at(5, 13), at(5, 17)]),
    ],
)
def test_reading_cron(text, expected):
    assert list(islice(Cron(text).after(START), len(expected))) == expected


@pytest.mark.parametrize(
    "text", ["", "10:00", "* * * *", "60 * * * *", "0 9 * * mo", "*/0 * * * *", "0 5-2 * * *",
             "0 -1 * * *", "0 9 * * 8"]  # fmt: skip
)
def test_what_is_no_cron(text):
    with pytest.raises(DomainError):
        Cron(text)


@pytest.mark.parametrize(
    ("poll", "problem"),
    [
        (Poll(" ", every=60, until=TONIGHT), "nothing to check"),
        (Poll("x", every=14, until=TONIGHT), "15 minutes"),
        (Poll("x", every=60), "when it ends"),
        (Poll("x", every=60, until=at(20)), "14 days"),
        (Poll("x", every=60, until=at(4, 9)), "in the future"),
        (Poll("x"), "when to check"),
        (Poll("x", every=60, cron=["0 9 * * *"], until=TONIGHT), "either"),
        (Poll("x", cron=["0 9 * * *", "10 9 * * *"], until=at(6)), "15 minutes"),
        (Poll("x", cron=["50 9 * * *", "0 10 * * *"], until=at(6)), "15 minutes"),
        (Poll("x", cron=["0 9 * * *"], until=at(4, 12)), "before the first"),
        (Poll("x", cron=["0 9 30 2 *"]), "before the first"),
    ],
)
def test_limits(poll, problem):
    with pytest.raises(DomainError, match=problem):
        check(poll, START)


def test_what_the_card_says():
    assert spoken_timing(Poll("x", every=40)) == "every 40 minutes"
    assert spoken_timing(Poll("x", every=60)) == "every hour"
    assert spoken_timing(Poll("x", every=120)) == "every 2 hours"
    assert upcoming(WISHES, START, 3) == [START, at(4, 11), at(4, 12)]
    assert upcoming(Poll("x", until=at(5, 9)), START, 3) == [at(5, 9)]
    twice = Poll("x", cron=["0 9 * * *", "0 9,17 * * *"], until=at(5, 12))
    assert upcoming(twice, START, 3) == [at(4, 17), at(5, 9)]
    assert isinstance(upcoming(twice, START, 1)[0], datetime)
