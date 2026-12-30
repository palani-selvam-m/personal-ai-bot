"""Other people's assistants from the asker's agent, its follow-ups, and the answering bot.

No AI is called: the models are stand-ins with fixed replies.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace

import pytest
from langchain_core.tools import tool

from assistant.application.ports.requests import Reply
from assistant.application.use_cases.ask_people import Asked, PeopleQuestion, Said
from assistant.application.use_cases.manage_jobs import ManageJobs
from assistant.application.use_cases.run_jobs import RunJobs
from assistant.config import Settings
from assistant.domain.entities.answer import Source
from assistant.domain.entities.identity import SINGLE_USER, Identity
from assistant.domain.entities.job import Colleague, Job
from assistant.domain.policies.access import RequestType, Sharing
from assistant.infrastructure.agent import answer_for_others
from assistant.infrastructure.agent.answer_for_others import AgreedSources, Bots
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.nodes import specialist, supervise, write
from assistant.infrastructure.agent.nodes.supervise import Plan, plan_schema
from assistant.infrastructure.org.profiles import Profiles
from tests.unit.company import ELI, ID, PretendJev, Store, now
from tests.unit.test_agent_graph import (
    FakeGmail,
    FakeJev,
    FakeMcp,
    FakeSpecialistModel,
    FakeSupervisor,
    FakeWriter,
    plan,
)
from tests.unit.test_jobs import START, FakeChats, FakeJobs, FakeScheduler

ELI_JOB = Job("Ask Eli", Colleague("Eli", ID[ELI], "Approved?", ["messages_summary"], now()))


class PretendPeople:
    """In place of AskPeople."""

    def __init__(self, *said, jobs=(), available=True):
        self.offered = available
        self.said, self.jobs, self.asked = said, list(jobs), []

    async def available(self):
        return self.offered

    async def __call__(self, questions, tell):
        self.asked.append(questions)
        tell("Asking Eli")
        return Asked(list(self.said), self.jobs, ["Eli: slow"])


@pytest.fixture
def agent(monkeypatch):
    def make(people, *plans):
        make.supervisor, make.writer = FakeSupervisor(*plans), FakeWriter()
        monkeypatch.setattr(supervise, "chat_model", lambda _: make.supervisor)
        monkeypatch.setattr(write, "chat_model", lambda _: make.writer)
        monkeypatch.setattr(
            specialist, "chat_model", lambda _: FakeSpecialistModel(messages=iter([]))
        )
        settings = Settings(_env_file=None, openai_api_key="test")
        return LangGraphAgent(settings, FakeGmail(), FakeMcp(), FakeJev(), ask_people=people)

    return make


def people_plan(*names, specialists=()):
    question = {"questions": ["Is the banner approved?"], "names": list(names)}
    return plan(*specialists).model_copy(
        update={"people": Plan(assignments=[], needs_followup=False, people=[question]).people}
    )


ELI_SAID = Said("Eli", "Is the banner approved?", "Eli says yes.")


def test_one_colleagues_answer_is_passed_on_unchanged_with_its_card(agent):
    people = PretendPeople(ELI_SAID, jobs=[ELI_JOB])
    made = agent(people, people_plan("Eli"))
    answer = asyncio.run(made.ask("Ask Eli", [], can_ask_people=True))
    assert people.asked == [[PeopleQuestion("Is the banner approved?", ["Eli"])]]
    assert (answer.text, answer.jobs, answer.warnings) == (
        "Eli says yes.",
        [ELI_JOB],
        ["Eli: slow"],
    )
    assert agent.writer.sent is None
    assert answer.sources == [
        Source("colleague", "Asked Eli's assistant", "Is the banner approved?")
    ]


def test_only_questions_that_reached_someone_are_shown_as_asked(agent):
    people = PretendPeople(Said("Eli", "Late?", "No answer.", False), ELI_SAID)
    answer = asyncio.run(
        agent(people, people_plan("Eli")).ask("Ask Eli", [], can_ask_people=True)
    )
    assert [s.detail for s in answer.sources] == ["Is the banner approved?"]


def test_every_part_reaches_the_colleague_in_one_question(agent):
    parts = ["What did Eli work on in December?", " ", " And the low hours on 28 December? " * 9]
    planned = people_plan("Eli")
    planned.people[0].questions = parts
    people = PretendPeople(ELI_SAID)
    asyncio.run(agent(people, planned).ask("Ask Eli", [], can_ask_people=True))
    assert people.asked == [[PeopleQuestion(f"{parts[0]} {parts[2].strip()}", ["Eli"])]]


def test_colleagues_and_own_records_are_combined(agent):
    made = agent(PretendPeople(ELI_SAID), people_plan(specialists=("task",)))
    answer = asyncio.run(made.ask("status?", [], can_ask_people=True))
    assert answer.text == "Merged."
    findings = agent.writer.sent[-1]["content"]
    said = "[said by Eli's assistant, which was asked only: Is the banner approved?]"
    assert said in findings
    assert findings.count("gave no\nanswer") + findings.count("gave no answer") == 1  # only Eli
    assert "[looked up for the user in the ERP, asked to: check task]" in findings


@pytest.mark.parametrize("why", ["not local", "nobody below"])
def test_others_are_not_asked_when_that_is_not_on_offer(agent, why):
    people = PretendPeople(ELI_SAID, available=why != "nobody below")
    made = agent(people, people_plan("Eli", specialists=("task",)))
    asyncio.run(made.ask("Ask Eli", [], can_ask_people=why != "not local"))
    assert people.asked == []
    assert "Other\npeople have assistants" not in agent.supervisor.sent[0][0]["content"]


def test_what_a_mail_says_cannot_have_others_asked(agent):
    """After anything written by others was read, the choice is no longer offered."""
    people = PretendPeople(ELI_SAID)
    made = agent(people, plan("communication", followup=True), people_plan("Eli"))
    asyncio.run(made.ask("Read my mail", [], can_ask_people=True))
    first, second = (messages[0]["content"] for messages in agent.supervisor.sent)
    assert "ask Meena's agent" in first and "ask Meena's agent" not in second
    assert people.asked == []


def test_the_choice_is_missing_from_the_schema_unless_offered():
    assert "people" not in plan_schema(["task"]).model_json_schema()["required"]
    offered = plan_schema(["task"], can_ask_people=True).model_json_schema()
    assert "people" in offered["required"]


# Follow-ups


class World:
    def __init__(self, *replies):
        self.replies, self.asked, self.withdrawn = list(replies), [], []
        self.now = START
        self.jobs, self.chats, self.scheduler = FakeJobs(self), FakeChats(), FakeScheduler()
        self.manage = ManageJobs(self.jobs, self.scheduler, lambda: self.now, self.withdraw)
        self.run = RunJobs(
            self.jobs, None, None, None, None, self.chats, START.tzinfo,
            self.ask_owner, self.withdraw,
        )  # fmt: skip

    async def ask_owner(self, job):
        self.asked.append(job.id)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def withdraw(self, job):
        self.withdrawn.append(job.id)

    async def start(self):
        until = START + timedelta(days=3)
        details = Colleague("Eli", ID[ELI], "Approved?", ["mail_summary"], until)
        (job,) = await self.jobs.add([Job("Ask Eli", details)], "chat")
        assert self.asked == []  # nothing before the button
        return await self.manage.confirm(job.id)

    async def go_on(self, job, steps=20):
        for _ in range(steps):
            at = await self.run.step(job.id, self.now)
            if at is None:
                return (await self.jobs.get([job.id]))[0]
            self.now = at
        return (await self.jobs.get([job.id]))[0]


def test_the_answer_comes_back_to_the_chat():
    async def test():
        waiting = Reply("waiting")
        world = World(waiting, ConnectionError("away"), waiting, Reply("answered", "Yes."))
        job = await world.go_on(await world.start())
        assert (job.status, job.result) == ("done", "Eli answered:\n\nYes.")
        assert world.withdrawn == [job.id]  # their side keeps nothing
        assert "Yes." in str(world.chats.__dict__)

    asyncio.run(test())


@pytest.mark.parametrize("reply", [Reply("refused", "They declined to answer."), Reply("failed")])
def test_no_answer_is_said_too(reply):
    async def test():
        world = World(reply)
        job = await world.go_on(await world.start())
        assert job.status == "failed" and job.result.startswith("No answer from Eli.")

    asyncio.run(test())


def test_stopping_it_takes_the_question_back():
    async def test():
        world = World(Reply("waiting"))
        job = await world.start()
        await world.go_on(job, steps=2)
        assert (await world.manage.cancel(job.id)).status == "cancelled"
        assert world.withdrawn == [job.id]
        assert await world.run.step(job.id, world.now) is None

    asyncio.run(test())


def test_once_the_colleague_decided_the_job_does_not_wait_for_its_next_look():
    async def test():
        world = World(Reply("waiting"), Reply("waiting"), Reply("refused", "They declined."))
        job, other = await world.start(), await world.start()
        for one in (job, other):
            await world.run.step(one.id, world.now)
        await world.run.answered(lambda job_id: job_id == job.id, world.now)
        states = [j.status for j in await world.jobs.get([job.id, other.id])]
        assert states == ["failed", "running"]  # nobody else's question was looked at
        assert world.asked == [job.id, other.id, job.id]
        assert await world.run.step(job.id, world.now) is None  # the regular look finds it over
        assert len(world.chats.saved) == 1

    asyncio.run(test())


def test_looking_twice_at_the_same_moment_gives_one_result():
    async def test():
        world = World(Reply("answered", "Yes."))
        job = await world.start()
        await asyncio.gather(*(world.run.step(job.id, world.now) for _ in range(3)))
        assert len(world.chats.saved) == 1

    asyncio.run(test())


# The bot that answers for its owner


@tool
def get_list(doctype: str, fields: list | None = None, filters: dict | None = None) -> str:
    """List records."""
    return f"records of {doctype}"


@tool
def run_report(report_name: str) -> str:
    """Run a report."""
    return "pay"


class Erp:
    configured = ["erp", "teams"]
    teams_signed_in = False

    @asynccontextmanager
    async def tools(self, source):
        yield [get_list, run_report]


def test_a_bot_reads_only_agreed_sources_and_records():
    async def test():
        agreed = AgreedSources(Erp(), {"erp"})
        assert agreed.configured == ["erp"]
        with pytest.raises(PermissionError):
            async with agreed.tools("teams"):
                pass
        async with agreed.tools("erp") as tools:
            assert [t.name for t in tools] == ["get_list"]
            assert await tools[0].ainvoke({"doctype": "Task"}) == "records of Task"
            assert "Not allowed" in await tools[0].ainvoke({"doctype": "Salary Slip"})

    asyncio.run(test())


def test_the_answering_bot_gets_no_memory_no_people_and_nothing_to_change(monkeypatch):
    made = {}

    class Agent:
        def __init__(self, settings, gmail, mcp, jev, memory=None, outlook=None, ask_people=None):
            made.update(gmail=gmail, mcp=mcp, memory=memory, outlook=outlook, people=ask_people)

        async def ask(self, question, history, *allowed, **more):
            made.update(question=question, history=history, allowed=(allowed, more))
            return SimpleNamespace(text="Fine.", warnings=["https://erp.example failed: token x"])

    monkeypatch.setattr(answer_for_others, "LangGraphAgent", Agent)
    person = SimpleNamespace(
        mcp=Erp(),
        gmail=SimpleNamespace(connected=True),
        outlook=None,
        config=SimpleNamespace(erp=lambda: {"url": "https://erp.example"}),
        erp_oauth=SimpleNamespace(signed_in=lambda url: True),
    )
    bots = Bots(None, PretendJev(configured=False), lambda user_id: person)
    # Teams is there, but not signed in to.
    assert asyncio.run(bots.connected(ID[ELI])) == {"erp", "gmail"}
    answer = asyncio.run(bots.answer(ID[ELI], "Karthik", "Eli", "Late?", {"erp"}))
    assert (made["memory"], made["people"], made["outlook"]) == (None, None, None)
    assert (made["history"], made["allowed"]) == ([], ((), {}))
    assert (made["gmail"].connected, made["mcp"].configured) == (False, ["erp"])
    assert "the work of Eli" in made["question"]
    assert "Karthik, a colleague" in made["question"] and "Late?" in made["question"]
    assert answer.warnings == ["Not everything could be checked."]  # no details of the connection


# What a person works on


class ErpWithProjects:
    configured = ["erp"]

    def __init__(self, down=False):
        self.down, self.reads = down, 0

    @asynccontextmanager
    async def tools_for_actions(self, server, names):
        self.reads += 1
        if self.down:
            raise ConnectionError("away")
        answers = {
            "Employee": [
                {"name": "E-0", "user_id": ELI, "status": "Left"},
                {"name": "E-1", "user_id": ELI, "status": "Active", "designation": "Designer"},
            ],
            "Task": [{"project": "P-1"}, {"project": "P-1"}, {"project": None}],
            "Project": [{"name": "P-1", "project_name": "Banner"}],
        }

        @tool
        def get_current_user() -> str:
            """Who."""
            return json.dumps({"status": "success", "data": {"user": ELI}})

        @tool("get_list")
        def rows(
            doctype: str, filters: dict, fields: list, limit: int = 1, order_by: str = ""
        ) -> str:
            """Rows."""
            return json.dumps({"status": "success", "data": answers[doctype]})

        yield [get_current_user, rows]


def test_projects_come_from_the_erp_only_while_it_is_shared():
    async def test():
        eli = Identity(ID[ELI], "E-1", ELI, "Eli Thomas")
        store = Store(joined=())
        profiles, erp = Profiles(store), ErpWithProjects()
        await profiles.refresh(eli, erp)
        await profiles.refresh(eli, erp)  # still fresh
        assert erp.reads == 1
        kept = store.bots[ID[ELI]]
        assert (kept.name, kept.role, kept.projects) == ("Eli Thomas", "Designer", ["Banner"])

        await profiles.refresh(eli, ErpWithProjects(down=True), now=True)
        assert store.bots[ID[ELI]].projects == ["Banner"]
        await store.save_sharing(ID[ELI], RequestType.TASK_STATUS, Sharing.ASK)
        await profiles.refresh(eli, erp, now=True)
        assert (store.bots[ID[ELI]].projects, erp.reads) == ([], 1)

        await profiles.refresh(SINGLE_USER, erp)  # the single user, without sign-in
        assert set(store.bots) == {ID[ELI]}

    asyncio.run(test())
