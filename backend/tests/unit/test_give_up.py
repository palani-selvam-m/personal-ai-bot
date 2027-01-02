"""How long people are waited for: chosen on the card, counted from the click, changed later."""

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from assistant.application.ports.requests import Reply
from assistant.application.use_cases.manage_jobs import GiveUp
from assistant.domain.entities.job import Chain, Colleague, Job, Notice, Reminder, Target, Watch
from assistant.domain.errors import DomainError
from assistant.domain.policies.jobs import after, wait
from assistant.infrastructure.agent.nodes.supervise import PlannedQuestion, questions_for
from tests.unit.company import ID, KARTHIK, KUMARESAN, now
from tests.unit.test_chain import firm, follow  # noqa: F401
from tests.unit.test_jobs import RAVI, START, ZONE, World, at, question
from tests.unit.test_requests import ELI, TEAMS, company, drafted, waiting_question  # noqa: F401

TEAM = [Target("Eli", ID[ELI], [])]
OF_A_DAY = [
    Colleague("Eli", ID[ELI], "Done?", ["question"], at(5, 10), hours=24),
    Chain("Done?", TEAM, at(5, 10), hours=24),
    question(people=[RAVI], reminders=[], deadline=at(5, 10), hours=24),
]
WATCH = Watch("Task", "T-1", "", "", "Working", ["Completed"], at(8))


async def card(world, details):
    (job,) = await world.store.add([Job("A job", details)], None)
    return job.id


def test_a_wait_that_would_end_on_a_sunday_goes_on_for_a_day():
    assert after(24, at(5, 10)) == at(6, 10)
    assert after(24, at(9, 18)) == at(11, 18)  # from a Saturday
    assert after(168, at(4, 9)) == at(11, 9)


def test_what_the_user_said_counts_and_nonsense_gives_the_usual_day():
    assert wait(at(8, 18), START) == (at(8, 18), 0)
    assert wait(None, START) == (at(5, 10), 24)
    assert wait(at(1), START) == (at(5, 10), 24)  # in the past
    assert wait(START + timedelta(minutes=5), START) == (at(5, 10), 24)
    assert START + timedelta(days=13) < wait(at(30), START)[0] < START + timedelta(days=14)


@pytest.mark.parametrize("details", OF_A_DAY)
def test_the_time_begins_with_the_click_and_not_with_the_card(details):
    async def test():
        world = World()
        number = await card(world, details)
        world.now = at(5, 8)  # the card waited for 22 hours
        job = await world.manage.confirm(number)
        assert job.details.deadline == at(6, 8)

    asyncio.run(test())


@pytest.mark.parametrize("details", [*OF_A_DAY, WATCH])
def test_the_user_chooses_on_the_card(details):
    async def test():
        world = World()
        end = lambda job: getattr(job.details, "deadline", None) or job.details.until  # noqa: E731
        job = await world.manage.confirm(await card(world, details), give_up=GiveUp(hours=72))
        assert end(job) == at(7, 10)
        chosen = GiveUp(until=at(12, 15))
        job = await world.manage.confirm(await card(world, details), give_up=chosen)
        assert end(job) == at(12, 15)
        for bad in (GiveUp(until=at(4, 10, 30)), GiveUp(until=at(3)), GiveUp(until=at(19)),
                    GiveUp()):  # fmt: skip
            with pytest.raises(DomainError):
                await world.manage.confirm(await card(world, details), give_up=bad)

    asyncio.run(test())


def test_a_look_at_one_moment_has_no_end_to_choose():
    async def test():
        world = World()
        number = await card(world, replace(WATCH, only_at_end=True))
        with pytest.raises(DomainError, match="can't be changed"):
            await world.manage.confirm(number, give_up=GiveUp(hours=24))

    asyncio.run(test())


def test_a_running_one_is_given_more_time_and_looked_at_at_once():
    async def test():
        world = World()
        number = await card(world, WATCH)
        with pytest.raises(DomainError, match="no longer running"):
            await world.manage.change(number, GiveUp(hours=24))
        await world.manage.confirm(number)
        world.now = at(6)
        job = await world.manage.change(number, GiveUp(until=at(15)))
        assert (job.details.until, world.scheduler.woken) == (at(15), [number])
        with pytest.raises(DomainError, match="14 days from the start"):
            await world.manage.change(number, GiveUp(until=at(19)))
        world.now = at(15, 1)
        with pytest.raises(DomainError, match="has expired"):
            await world.manage.change(number, GiveUp(hours=24))
        assert len(world.scheduler.woken) == 1

    asyncio.run(test())


def test_a_reminder_that_is_still_to_come_has_to_fit():
    async def test():
        world = World()
        ask = question(people=[RAVI], reminders=[Reminder(at(6, 11), "News?")], deadline=at(8, 17))
        number = await card(world, ask)
        await world.manage.confirm(number)
        with pytest.raises(DomainError, match="last reminder"):
            await world.manage.change(number, GiveUp(until=at(5, 17)))
        world.now = at(6, 12)
        job = await world.manage.change(number, GiveUp(until=at(6, 17)))
        assert job.details.deadline == at(6, 17)

    asyncio.run(test())


def test_the_person_asked_has_the_same_time_and_gets_the_new_one(company):  # noqa: F811
    async def test():
        ask = lambda until, user=KUMARESAN: company.network.ask_owner(  # noqa: E731
            ID[user], company.store.bot(ELI), "Done?", [TEAMS], "job-1", until=until)  # fmt: skip
        first, later = now() + timedelta(days=5), now() + timedelta(days=7)
        assert isinstance(await ask(first), Reply)
        (request,) = company.store.requests.values()
        assert request.expires_at == first
        await ask(later)
        (request,) = company.store.requests.values()
        assert request.expires_at == later
        await ask(now() + timedelta(days=40))  # more than anyone may
        await ask(now() - timedelta(days=1))
        await waiting_question(company)
        (request,) = company.store.requests.values()
        assert request.expires_at == later
        await drafted(company)

    asyncio.run(test())


def test_more_time_reaches_every_step_of_a_question_that_was_passed_on(firm):  # noqa: F811
    async def test():
        firm.bots.gaps = {KUMARESAN: "- mail", ELI: "- mail"}
        step, _, manage, number = await follow(firm)
        await step()
        (request,) = await firm.store.waiting(ID[ELI])
        later = now() + timedelta(days=9)
        later += timedelta(days=later.weekday() == 6)
        manage._scheduler.wake = lambda job: asyncio.sleep(0)
        await manage.change(number, GiveUp(until=later))
        await step()
        (moved,) = await firm.store.waiting(ID[ELI])
        assert request.expires_at < moved.expires_at == later
        assert {leg.expires_at for leg in firm.legs.rows.values() if leg.open} == {later}
        await firm.answers(ELI)
        _, job = await step()
        assert job.status == "done"

    asyncio.run(test())


def test_by_friday_in_the_chat_is_on_the_card(firm):  # noqa: F811
    async def test():
        asked = PlannedQuestion(questions=["Is it done?"], names=["Eli"], until="2027-01-08T18:00")
        (item,) = questions_for([asked], ["Ask Eli, I need it by Friday"], zone=ZONE)
        assert item.until == datetime(2027, 1, 8, 18, tzinfo=ZONE)
        for nothing in ("", "soon"):
            odd = asked.model_copy(update={"until": nothing})
            assert questions_for([odd], ["Ask Eli"], zone=ZONE)[0].until is None

        people, friday = firm.asks(KARTHIK), now() + timedelta(days=4)
        from assistant.application.use_cases.ask_people import Contact

        contact = Contact("Eli Thomas", user_id=ID[ELI])
        notice = (await people.prepare("Hi", [contact], friday)).job.details
        assert isinstance(notice, Notice) and (notice.deadline, notice.hours) == (friday, 0)
        assert (await people.prepare("Hi", [contact])).job.details.hours == 24

    asyncio.run(test())
