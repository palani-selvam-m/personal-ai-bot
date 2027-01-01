"""Telling people something: those found in the ERP, or named, each through a card of their own.

No AI, ERP or database: everything is a stand-in, and nobody's assistant may be asked to answer.
"""

import asyncio
import json
from datetime import timedelta

import pytest
from langchain_core.tools import StructuredTool

from assistant.application.use_cases.ask_people import Contact, PeopleQuestion
from assistant.application.use_cases.manage_jobs import ManageJobs, Telling
from assistant.application.use_cases.orchestrator import request_id_of
from assistant.application.use_cases.run_jobs import RunJobs
from assistant.domain.entities.job import Notice, Recipient
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import MAX_AT_ONCE
from assistant.domain.policies.team_chart import Place
from assistant.infrastructure.agent.contact import contact_tool
from assistant.infrastructure.agent.nodes.supervise import Plan, plan_schema
from tests.unit.company import ELI, ID, KARTHIK, KUMARESAN, MIA, PALANI, now
from tests.unit.test_agent_graph import plan
from tests.unit.test_chain import EVERYTHING, OFF, Chain, Chats, Scheduler
from tests.unit.test_colleagues import PretendPeople, agent  # noqa: F401
from tests.unit.test_jobs import CHAT, ZONE, FakeJobs

TEXT = "Your mock interview is due soon. Please take it."


class Clock:
    now = now()


@pytest.fixture
def firm(tmp_path):
    return Chain(tmp_path)


def people_of(firm, user=KARTHIK):
    people = firm.asks(user)
    people._chain = firm.chain
    return people


def employee(email, name="", *about):
    return Contact(name or email, employee_id=f"E-{email}", about=list(about))


async def told(firm, contacts, direct=False, **telling):
    """A card as the chat prepares it, confirmed by the click."""
    people, chats, store = people_of(firm), Chats(), FakeJobs(Clock)
    prepared = await people.prepare(TEXT, contacts)
    (job,) = await store.add([prepared.job], CHAT)
    manage = ManageJobs(store, Scheduler(), now, people.withdraw)
    telling = Telling(**telling) if telling else None
    await manage.confirm(job.id, direct=direct, telling=telling)
    jobs = RunJobs(store, None, None, None, None, chats, ZONE, None, people.withdraw,
                   notify=people.notify)  # fmt: skip

    async def step(moment=None):
        after = await jobs.step(job.id, moment or now())
        await firm.settle()
        return after, store.kept[job.id]

    step.jobs, step.manage, step.chats, step.id = jobs, manage, chats, job.id
    return step


def test_the_card_says_who_can_be_told_and_why_others_cannot(firm):
    async def test():
        del firm.store.bots[ID[MIA]]
        people = people_of(firm, KUMARESAN)
        prepared = await people.prepare(TEXT, [
            employee(ELI, "Eli", "Mock 1"), employee(MIA, "Mia"), Contact("Kavitha", "E-77"),
            employee(KUMARESAN, "Me", "Mock 9"),
        ])  # fmt: skip
        notice = prepared.job.details
        assert [(p.person, p.about, p.through) for p in notice.people] == [
            ("Eli Thomas", ["Mock 1"], [])
        ]
        assert [(p.person, p.why_not) for p in notice.others] == [
            ("Mia", "not below you on the Team Chart"), ("Kavitha", "not on Autobot yet")
        ]  # fmt: skip
        assert "Me: the user themselves" in prepared.text and "Nothing was sent" in prepared.text
        assert firm.store.requests == {}

    asyncio.run(test())


def test_the_user_is_known_by_employee_id_too(firm):
    prepared = asyncio.run(people_of(firm).prepare(TEXT, [Contact("Somebody", "E-1", about=["T"])]))
    assert prepared.job is None and "the user themselves" in prepared.text


def test_everyone_gets_only_their_own_records_and_no_assistant_answers(firm):
    async def test():
        firm.store.choices[ID[ELI]] = OFF  # nothing is read, so there is nothing to share
        firm.store.choices[ID[PALANI]] = EVERYTHING
        step = await told(firm, [employee(ELI, "", "Eli's mock"), employee(PALANI, "", "P's mock")])
        after, job = await step()
        assert after
        (for_eli,) = await firm.store.waiting(ID[ELI])
        (for_palani,) = await firm.store.waiting(ID[PALANI])
        assert for_eli.question == f"{TEXT}\n\nThis is about:\n- Eli's mock"
        assert "Eli" not in for_palani.question and "P's mock" in for_palani.question
        assert (for_eli.notice, for_eli.status, for_eli.requester) == (
            True, "pending", ID[KUMARESAN])  # fmt: skip
        assert for_eli.origin == ID[KARTHIK]  # so the card says who began it
        assert await firm.store.waiting(ID[KUMARESAN]) == []  # only passes it on

        await firm.answers(ELI, "Got it.")
        _, job = await step()
        assert (job.status, job.progress) == ("running", "1 of 2 answered")
        assert job.result == "- **Eli Thomas**: Got it."
        await firm.answers(PALANI, "On Friday.", send=False)
        after, job = await step()
        assert (after, job.status) == (None, "done")
        assert job.result.splitlines()[:2] == [
            "- **Eli Thomas**: Got it.", "- Palani M: declined to answer"]  # fmt: skip
        assert "It went through Kumaresan S, who can see it too." in job.result
        assert len(step.chats.said) == 1 and firm.legs.rows == {}
        assert firm.bots.asked == firm.bots.checked == firm.bots.combined == firm.bots.told == []

    asyncio.run(test())


def test_directly_skips_those_in_between_who_only_learn_that(firm):
    async def test():
        step = await told(firm, [employee(ELI), employee(PALANI)], direct=True)
        await step()
        (for_eli,) = await firm.store.waiting(ID[ELI])
        assert (for_eli.requester, len(await firm.store.waiting(ID[PALANI]))) == (ID[KARTHIK], 1)
        (skipped,) = [e for (who, _), e in firm.store.exchanges.items() if who == ID[KUMARESAN]]
        assert (skipped.question, skipped.note) == ("", "Karthik V asked Eli Thomas directly.")

    asyncio.run(test())


def test_an_answer_wakes_the_waiting_job_at_once(firm):
    async def test():
        step = await told(firm, [employee(PALANI)])
        await step()
        await firm.answers(PALANI, "Got it.")
        ((asker, root),) = firm.told_done
        await step.jobs.answered(lambda key: request_id_of(asker, key) == root, now())
        assert "Got it." in step.chats.said[0]

    asyncio.run(test())


def test_silence_is_named_and_stopping_takes_it_back(firm):
    async def test():
        step = await told(firm, [employee(PALANI)])
        await step()
        job = step.manage._store.kept[step.id]
        firm.time = later = job.details.deadline + timedelta(minutes=5)
        await step(later)
        after, job = await step(later)
        assert (after, job.status, job.result) == (
            None, "failed", "- Palani M: did not answer in time")  # fmt: skip

        step = await told(firm, [employee(ELI)])
        firm.time = now()
        await step()
        await step.manage.cancel(step.id)
        assert await firm.store.waiting(ID[ELI]) == [] and firm.legs.rows == {}

    asyncio.run(test())


def test_only_what_the_user_left_on_the_card_goes_out(firm):
    async def test():
        step = await told(
            firm, [employee(PALANI), employee(KUMARESAN)], people=[ID[PALANI]], message=" Changed. "
        )
        await step()
        assert (await firm.store.waiting(ID[PALANI]))[0].question == "Changed."
        assert await firm.store.waiting(ID[KUMARESAN]) == []
        for wrong in ({"people": [], "message": "x"}, {"people": [ID[PALANI]], "message": " "}):
            with pytest.raises(DomainError):
                await told(firm, [employee(PALANI)], **wrong)
        with pytest.raises(DomainError):  # not somebody who was never on it
            await told(firm, [employee(PALANI)], people=[ID[MIA]], message="x")

    asyncio.run(test())


def test_many_people_need_one_more_click(firm):
    async def test():
        store = FakeJobs(Clock)
        crowd = [Recipient(f"P{i}", str(i)) for i in range(MAX_AT_ONCE + 1)]
        from assistant.domain.entities.job import Job

        (job,) = await store.add(
            [Job("Tell", Notice(TEXT, crowd, now() + timedelta(days=1)))], CHAT)  # fmt: skip
        manage, ids = ManageJobs(store, Scheduler(), now), [p.user_id for p in crowd]
        with pytest.raises(DomainError, match="11 people"):
            await manage.confirm(job.id, telling=Telling(ids, TEXT))
        assert store.kept[job.id].status == "waiting"
        done = await manage.confirm(job.id, telling=Telling(ids, TEXT, True))
        assert done.status == "running"

    asyncio.run(test())


def test_more_than_ten_are_not_asked_without_a_click(firm, monkeypatch):
    from assistant.application.use_cases import ask_people

    monkeypatch.setattr(ask_people, "MAX_AT_ONCE", 1)
    asked = firm.ask(KARTHIK, "How is it?", "Palani", "Kumaresan")
    assert firm.bots.asked == [] and len(asked.jobs) == 1
    assert [t.person for t in asked.jobs[0].details.people] == ["Palani M", "Kumaresan S"]
    assert "Nothing was asked yet" in asked.said[0].text


def test_a_message_to_confirm_cannot_be_drafted_or_talked_over(firm):
    async def test():
        step = await told(firm, [employee(PALANI)])
        await step()
        (request,) = await firm.store.waiting(ID[PALANI])
        door = firm.container.orchestrator
        with pytest.raises(DomainError):
            await door.redraft(ID[PALANI], request.id)
        with pytest.raises(DomainError):
            await door.talk(ID[PALANI], request.id, "Look again", "")
        assert (await firm.store.get(request.id)).status == "pending"

    asyncio.run(test())


def test_nobody_is_told_who_is_no_longer_below(firm):
    async def test():
        step = await told(firm, [employee(PALANI), employee(ELI)], direct=True)
        firm.org.put(ELI, "employee")  # moved away before it went out
        await step()
        assert await firm.store.waiting(ID[ELI]) == []
        assert len(await firm.store.waiting(ID[PALANI])) == 1

    asyncio.run(test())


# Names and mentions


@pytest.mark.parametrize("name", ["Eli's Assitant", "eli agent", "Eli Thomas’s assistant", "Eli"])
def test_what_an_assistant_is_called_is_not_part_of_a_name(firm, name):
    firm.ask(KUMARESAN, "Is it done?", name)
    assert firm.bots.who == [ELI]


def test_a_similar_name_is_only_suggested(firm):
    asked = firm.ask(KARTHIK, "Is it done?", "Kumaresen")
    assert firm.bots.asked == [] and "Do you mean Kumaresan S?" in asked.said[0].text


def test_a_picked_person_is_known_exactly_and_checked_on_the_server(firm):
    async def test():
        people = people_of(firm, KUMARESAN)
        await people([PeopleQuestion("Done?", ids=(ID[ELI],))], lambda _: None)
        assert firm.bots.who == [ELI]  # though two are called Thomas
        assert [p.user_id for p in await people.mentioned([ID[MIA], ID[ELI], "x"])] == [ID[ELI]]
        asked = await people([PeopleQuestion("Done?", ids=(ID[MIA],))], lambda _: None)
        assert "not below you" in asked.said[0].text and firm.bots.who == [ELI]

    asyncio.run(test())


def test_the_list_for_mentions_has_only_those_below(firm):
    del firm.store.bots[ID[ELI]]
    found = firm.browser(KUMARESAN).get("/api/requests/people").json()
    assert [(p["name"], p["ready"]) for p in found] == [("Dev Thomas", True), ("Eli Thomas", False)]
    assert firm.browser(ELI).get("/api/requests/people").json() == []
    assert firm.browser().get("/api/requests/people").status_code == 401


# In the agent


class People(PretendPeople):
    def __init__(self):
        super().__init__()
        self.prepared = []

    async def mentioned(self, ids):
        return [Place(i, "Eli Thomas", "employee") for i in ids if i == ID[ELI]]

    async def prepare(self, message, contacts, until=None):
        from assistant.application.use_cases.ask_people import Prepared

        self.prepared.append((message, contacts))
        return Prepared("Nothing was sent. On the card: Eli.")


def contacting(*specialists, message=TEXT, from_erp=False, names=(), people=()):
    item = {"message": message, "from_erp": from_erp, "names": list(names), "until": ""}
    values = {"assignments": [], "needs_followup": False, "contact": [item], "people": list(people)}
    return plan(*specialists).model_copy(
        update={k: getattr(Plan(**values), k) for k in ("contact", "people")}
    )


def test_people_found_in_the_erp_are_only_offered_when_the_message_wants_it(agent):  # noqa: F811
    people = People()
    nobody = {"questions": ["Notify the available bots"], "names": []}
    made = agent(people, contacting(from_erp=True, people=[nobody]))
    answer = asyncio.run(made.ask("Notify whose task is due", [], can_ask_people=True))
    assert answer.text.endswith("+select_people.")  # the specialist was given the tool
    assert people.asked == [] and people.prepared == []

    made = agent(people, plan("task"))
    assert "select_people" not in asyncio.run(made.ask("Due?", [], can_ask_people=True)).text
    made = agent(people, contacting("task", from_erp=True))
    assert "select_people" not in asyncio.run(made.ask("Notify", [], can_ask_people=False)).text


def test_text_found_in_records_cannot_have_anyone_contacted(agent):  # noqa: F811
    people = People()
    later = contacting("communication", names=["Eli"])
    made = agent(people, plan("task", followup=True), later)
    asyncio.run(made.ask("What is due?", [], can_ask_people=True))
    assert people.prepared == [] and people.asked == []


def test_a_named_person_is_told_on_a_card(agent):  # noqa: F811
    people = People()
    made = agent(people, contacting(names=["Eli", "Dev"]))
    answer = asyncio.run(made.ask("Tell Eli and Dev", [], can_ask_people=True))
    assert people.prepared == [(TEXT, [Contact("Eli"), Contact("Dev")])]
    assert people.asked == [] and "On the card: Eli" in answer.text


def test_whoever_gets_a_teams_message_is_not_asked_through_their_assistant_too(agent):  # noqa: F811
    def asked(change_now):
        people = People()
        made = agent(people, plan().model_copy(update={"change_now": change_now}))
        asyncio.run(made.ask("Send @Eli hi", [], can_ask_people=True, mentions=[ID[ELI]]))
        return people.asked

    assert asked(False) and not asked(True)


def test_a_mention_reaches_exactly_that_person(agent):  # noqa: F811
    message, ids = "@Eli Thomas what is pending?", [ID[ELI], ID[MIA]]

    def asked(*plans):
        people = People()
        made = agent(people, *plans)
        asyncio.run(made.ask(message, [], can_ask_people=True, mentions=ids))
        return people

    # Even if the model overlooked it, or failed to plan anything
    (question,) = asked(plan()).asked[0]
    assert (question.question, question.names, question.ids) == (message, [], (ID[ELI],))
    named = {"questions": ["What is pending?"], "names": ["@Eli Thomas"]}
    planned = plan().model_copy(update={"people": contacting(people=[named]).people})
    (question,) = asked(planned).asked[0]
    assert (question.names, question.ids) == ([], (ID[ELI],))
    people = asked(contacting(names=["Eli Thomas"]))
    assert people.prepared == [(TEXT, [Contact("Eli Thomas", user_id=ID[ELI])])]
    assert people.asked == []


def test_the_schema_offers_contacting_only_with_people(agent):  # noqa: F811
    assert "contact" not in plan_schema(["task"]).model_fields
    assert "contact" in plan_schema(["task"], can_ask_people=True).model_fields


# The tool that puts people found in the ERP on the card


DUE = {"current_date": "2027-01-01"}
TASKS = {
    "T-1": {"employee": "E-1", "employee_name": "Eli", "subject": "Mock", **DUE},
    "T-2": {"employee": "E-1", "employee_name": "Eli", "subject": "Quiz", "current_date": None},
    "T-3": {"employee": None, "employee_name": "", "subject": "Lost", "current_date": None},
}  # fmt: skip


def erp():
    def get_list(doctype: str, filters: list, fields: list, limit: int) -> str:
        if doctype == "Secret":
            return json.dumps({"status": "error", "message": "Not permitted"})
        rows = TASKS if doctype == "Task" else {"E-2": {"employee_name": "Dev"}}
        found = [{"name": n, **rows[n]} for n in filters[0][2] if n in rows]
        return json.dumps({"status": "success", "data": found})

    return [StructuredTool.from_function(get_list, name="get_list", description="Reads")]


def test_whose_a_record_is_comes_from_the_erp_and_not_from_the_model():
    from assistant.application.use_cases.ask_people import Prepared
    from assistant.domain.entities.job import Job

    seen, jobs = [], []

    async def prepare(message, contacts):
        seen.append((message, contacts))
        people = [Recipient(c.name, c.employee_id, about=c.about) for c in contacts]
        return Prepared("On the card.", Job("Tell", Notice(message, people, now())))

    async def test():
        tool = contact_tool(erp(), jobs, TEXT, prepare)
        first = {"doctype": "Task", "records": ["T-1", "T-1", "T-3", "T-9"]}
        reply = await tool.ainvoke({"found": [first, {"doctype": "Secret", "records": ["S"]}]})
        assert "T-3: belongs to nobody." in reply and "T-9: was not found." in reply
        assert "Not permitted" in reply
        await tool.ainvoke({"found": [
            {"doctype": "Task", "records": ["T-1", "T-2"]},
            {"doctype": "Employee", "records": ["E-2"]},
        ]})  # fmt: skip

    asyncio.run(test())
    message, contacts = seen[-1]
    assert message == TEXT and len(jobs) == 1  # one card, however often it is called
    assert [(c.employee_id, c.name, c.about) for c in contacts] == [
        ("E-1", "Eli", ["Mock (T-1, due 2027-01-01)", "Quiz (T-2, due not set)"]),
        ("E-2", "Dev", []),
    ]
