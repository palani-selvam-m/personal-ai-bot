"""Other people's assistants from the asker's agent, its follow-ups, and the answering bot.

No AI is called: the models are stand-ins with fixed replies.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool

from assistant.application.ports.requests import BotAnswer, Checked, Line, Reply
from assistant.application.use_cases.ask_people import Asked, PeopleQuestion, Said
from assistant.application.use_cases.manage_jobs import ManageJobs
from assistant.application.use_cases.run_jobs import RunJobs
from assistant.config import Settings
from assistant.domain.entities.answer import Message, Source
from assistant.domain.entities.identity import SINGLE_USER, Identity
from assistant.domain.entities.job import Colleague, Job
from assistant.domain.policies.access import FOR_EACH, RequestType, Sharing, for_each
from assistant.infrastructure.agent import answer_for_others, pass_on, talk
from assistant.infrastructure.agent.answer_for_others import AgreedSources, Bots
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.nodes import specialist, supervise, write
from assistant.infrastructure.agent.nodes.supervise import Plan, plan_schema
from assistant.infrastructure.agent.sources import failed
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

    async def leads(self):
        return ["Kumaresan S"]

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


@pytest.fixture
def no_check(monkeypatch):
    async def review(*_, own):
        return Checked(["all"], False)

    monkeypatch.setattr(pass_on, "review", review)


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
    assert people.asked == [[PeopleQuestion("Ask Eli", ["Eli"])]]  # in the user's own words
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


REPORT = "Ask Eli for a short report: 1) Has our credit expired? 2) Who asked for the timesheets?"
SHORT = "Provide a short report."


def report(agent, monkeypatch, checked, *specialists, history=()):
    """As it happened: the model asked Eli only for "a short report"."""
    planned = people_plan("Eli", specialists=specialists)
    planned.people[0].questions = [SHORT, " "]
    seen = []

    async def review(settings, question, answer, own):
        seen.append((question, answer, own))
        if isinstance(checked, Exception):
            raise checked
        return checked

    monkeypatch.setattr(pass_on, "review", review)
    people = PretendPeople(ELI_SAID)
    asyncio.run(agent(people, planned).ask(REPORT, list(history), can_ask_people=True))
    ((question,),) = people.asked
    return question, seen


@pytest.mark.parametrize(
    "checked",
    [Checked(["all"], False), Checked([]), ConnectionError("away")],
    ids=["nothing found", "all found, but the user wants to hear it from Eli", "no check"],
)
def test_the_whole_message_goes_to_the_colleague(agent, monkeypatch, checked):
    question, seen = report(agent, monkeypatch, checked, "communication")
    assert question == PeopleQuestion(REPORT, ["Eli"])
    ((asked, found, own),) = seen
    assert asked == REPORT and "the user's own mailbox" in found and own is False


def test_what_the_users_own_sources_told_is_not_asked_again(agent, monkeypatch):
    checked = Checked(
        ["Who asked for the timesheets?"], answered=["Has our credit expired?"]
    )
    question, _ = report(agent, monkeypatch, checked, "task", "communication")
    assert question.question == REPORT
    assert question.wanted == (
        "Ask Eli for a short report: 1) [RESOLVED by the agent of the person who asks] "
        "Has our credit expired [/RESOLVED]? 2) Who asked for the timesheets?"
    )
    assert question.text.endswith(question.wanted)


def test_without_a_search_of_the_users_own_nothing_is_checked(agent, monkeypatch):
    question, seen = report(agent, monkeypatch, None)
    assert question == PeopleQuestion(REPORT, ["Eli"]) and seen == []


def test_later_in_a_chat_the_question_says_what_is_meant(agent, monkeypatch):
    history = [Message("user", "Who is Eli?"), Message("assistant", "A designer.")]
    question, _ = report(agent, monkeypatch, None, history=history)
    assert question.question == f"{REPORT}\n\nWhat is meant:\n- {SHORT}"


HOURS = "Why did Eli have fewer hours on 2026-12-28?"
CHAT = [
    Message("user", "Is the Azure invoice paid?"), Message("assistant", "Yes, SECRET-1."),
    Message("user", "Any short days in my team?"), Message("assistant", "Eli, 28 December."),
]  # fmt: skip
CHECK = "I want Eli to check in his Teams and let me know"


def leaning(agent, *also, history=CHAT, **said):
    """The user's message leans on something said earlier in the chat."""
    planned = people_plan("Eli")
    planned.people[0] = planned.people[0].model_copy(update={"questions": [HOURS], **said})
    planned.people.extend(also)
    people = PretendPeople(ELI_SAID)
    answer = asyncio.run(agent(people, planned).ask(CHECK, history, can_ask_people=True))
    return answer, people.asked


def test_the_subject_from_earlier_goes_along_and_nothing_else_of_the_chat(agent):
    _, (((question,)),) = leaning(agent, topic_from="1", about=[" Eli's hours on  2026-12-28"])
    assert question.question == (
        f"{CHECK}\n\nIt is about: Eli's hours on 2026-12-28\nWhat is meant:\n- {HOURS}"
    )
    prompt = agent.supervisor.sent[0][0]["content"]
    assert "[1] Any short days in my team?\n[2] Is the Azure invoice paid?\n" in prompt
    assert "SECRET-1" not in prompt  # only the user's own messages are listed there


def test_when_the_subject_is_unclear_the_user_is_asked_and_nobody_else(agent):
    could = ["Eli's hours on 28 December", "the Azure invoice"]
    answer, asked = leaning(agent, topic_from="unclear", about=could)
    assert asked == [] and agent.writer.sent is None  # word for word, without another call
    assert answer.text == (
        "What should I ask Eli about? It could be:\n- Eli's hours on 28 December\n"
        "- the Azure invoice\n\nTell me which one, or all of them. I have not asked anyone yet."
    )


def test_two_subjects_in_one_earlier_message_are_asked_back_only_once(agent):
    """As it happened: open tasks and hours were joined into one question."""
    two = {"topic_from": "1", "about": ["Eli's open tasks", "Eli's hours on 2026-12-28"]}
    answer, asked = leaning(agent, **two)
    assert asked == [] and "- Eli's open tasks\n- Eli's hours" in answer.text
    # "All of them" is an answer, so the same two are now passed on.
    history = [*CHAT, Message("user", CHECK), Message("assistant", answer.text)]
    _, (((question,)),) = leaning(agent, history=history, **two)
    assert "It is about: Eli's open tasks; Eli's hours on 2026-12-28\n" in question.question


@pytest.mark.parametrize(
    "said",
    [{"topic_from": "unclear"}, {"topic_from": "3", "about": [" "]}, {"topic_from": "1"}],
    ids=["nothing fits", "no such message", "no subject"],
)
def test_a_subject_that_cannot_be_right_is_not_passed_on(agent, said):
    answer, asked = leaning(agent, **said)
    assert asked == [] and "Name the subject or the day" in answer.text


def test_an_unclear_question_does_not_hold_up_the_one_for_somebody_else(agent):
    dev = people_plan("Dev").people[0]
    answer, (((question,)),) = leaning(agent, dev, topic_from="unclear")
    assert question.names == ["Dev"]
    assert "What should I ask Eli about?" in str(agent.writer.sent)


def test_only_messages_of_this_chat_can_be_named(agent):
    def offered(earlier):
        plan = plan_schema(["task"], can_ask_people=True, earlier=earlier).model_json_schema()
        return plan["$defs"]["PlannedAsking"]["properties"]["topic_from"]["enum"]

    assert offered(0) == ["message", "unclear"]
    assert offered(2) == ["message", "1", "2", "unclear"]


def test_people_asked_for_different_things_get_only_their_own_part(agent):
    planned = people_plan("Eli")
    other = planned.people[0].model_copy(update={"questions": ["Late?", "Why?"], "names": ["Dev"]})
    planned.people.append(other)
    people = PretendPeople(ELI_SAID)
    made = agent(people, planned)
    asyncio.run(made.ask("Ask Eli about the banner, Dev why it is late", [], can_ask_people=True))
    assert people.asked == [
        [PeopleQuestion("Is the banner approved?", ["Eli"]), PeopleQuestion("Late? Why?", ["Dev"])]
    ]


def test_a_second_round_still_comes_before_the_colleagues(agent, monkeypatch):
    order = []

    async def review(settings, question, answer, own):
        order.append(answer.count("looked up for the user"))
        return Checked(["x"], False)

    monkeypatch.setattr(pass_on, "review", review)
    first = people_plan("Eli", specialists=("task",)).model_copy(update={"needs_followup": True})
    people = PretendPeople(ELI_SAID)
    made = agent(people, first, plan("communication"))
    asyncio.run(made.ask(REPORT, [], can_ask_people=True))
    assert order == [2] and len(people.asked) == 1


IN_ELIS = "Find the welcome mail in Eli's inbox"


@pytest.mark.parametrize(
    ("task", "mailbox_of", "names", "asked"),
    [
        # As it happened: the user's own mailbox was searched for what was in Eli's.
        (IN_ELIS, "", ["Eli"], [("Did Eli get the mail?", ["Eli"])]),
        ("Did the mail come?", "Eli Thomas", ["Eli"],
         [("Did Eli get the mail?", ["Eli"])]),
        ("Did the mail come?", "Dev", ["Eli"],
         [("Is the banner approved?", ["Eli"]), ("Did the mail come?", ["Dev"])]),
    ],
)  # fmt: skip
def test_somebody_elses_mailbox_is_never_looked_for_in_the_users_own(
    agent, task, mailbox_of, names, asked
):
    planned = people_plan(*names)
    item = supervise.PlannedLookup(specialist="communication", task=task, mailbox_of=mailbox_of)
    people = PretendPeople(ELI_SAID)
    made = agent(people, planned.model_copy(update={"assignments": [item]}))
    answer = asyncio.run(made.ask("Did Eli get the mail?", [], can_ask_people=True))
    assert people.asked == [[PeopleQuestion(q, n) for q, n in asked]]
    assert answer.text == "Eli says yes." and answer.tools_used == []


@pytest.mark.parametrize(
    ("task", "mailbox_of"),
    [
        ("Find what Eli wrote to the user", ""),
        ("Find Eli's mail in my Gmail", "the user"),
        ("Find Eli's mail in Gmail", ""),
    ],
)
def test_the_users_own_mail_about_somebody_is_still_read(agent, no_check, task, mailbox_of):
    item = supervise.PlannedLookup(specialist="communication", task=task, mailbox_of=mailbox_of)
    planned = people_plan("Eli").model_copy(update={"assignments": [item]})
    assert supervise.to_their_assistants(planned) == planned
    people = PretendPeople(ELI_SAID)
    asyncio.run(agent(people, planned).ask("What did Eli send me?", [], can_ask_people=True))
    assert people.asked == [[PeopleQuestion("What did Eli send me?", ["Eli"])]]
    assert f"the user's own mailbox and Teams chats, asked to: {task}" in (
        agent.writer.sent[-1]["content"]
    )


def test_colleagues_and_own_records_are_combined(agent, no_check):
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
    assert "people" in offered["required"] and "mailbox_of" in str(offered)
    assert "mailbox_of" not in str(plan_schema(["task"]).model_json_schema())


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
        def __init__(self, settings, gmail, mcp, jev, memory=None, outlook=None, ask_people=None,
                     note=""):  # fmt: skip
            made.update(gmail=gmail, mcp=mcp, memory=memory, outlook=outlook, people=ask_people)
            made["note"] = note

        async def ask(self, question, history, *allowed, **more):
            made.update(question=question, history=history, allowed=(allowed, more))
            warnings = ["https://erp.example failed: token x"]
            used = ["get_list", "gmail_search", "suggest_actions"]
            failed = made.get("failed", [])
            return SimpleNamespace(
                text="Fine.", warnings=warnings, failed=failed, tools_used=used
            )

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
    assert made["question"] == "Late?"  # as if Eli had typed it
    assert "by Karthik, a colleague" in made["note"] and "about Eli in the third" in made["note"]
    asyncio.run(bots.answer(ID[ELI], "Karthik", "Kim", "Late?", {"erp"}, ["Eli", "Dev"]))
    assert "It is about Eli and Dev, who work for Kim." in made["note"]
    assert answer.warnings == ["Not everything could be checked."]  # no details of the connection
    made["failed"] = ["gmail"]
    answer = asyncio.run(bots.answer(ID[ELI], "Karthik", "Eli", "Late?", {"gmail"}))
    assert (answer.warnings, answer.failed) == ([], ["gmail"])


def test_a_word_of_the_owner_reaches_the_same_agent_with_the_whole_conversation(monkeypatch):
    seen = {}

    async def read(self, owner, text, sources, note, history=()):
        seen.update(text=text, sources=sources, note=note, history=history)
        return BotAnswer("Eli wrote it at 10:12.", looked=["teams"])

    monkeypatch.setattr(Bots, "_read", read)
    asks = {"say": "", "draft": "", "look_up": "Eli's message on 28 December", "where": ["Teams"]}
    model = Models(asks, {"say": "It is in the answer.", "draft": "I started late."})
    monkeypatch.setattr(talk, "chat_model", lambda _: model)
    lines = [Line("assistant", "I found nothing."), Line("owner", "Check my chat with Karthik")]
    bots = Bots(None, None, None)
    told = asyncio.run(
        bots.talk(ID[ELI], "Karthik", "Eli", "Why less hours?", lines, "", {"erp", "teams"})
    )
    assert [(m.role, m.content) for m in seen["history"]] == [
        ("user", "Karthik asks: Why less hours?"), ("assistant", "I found nothing."),
    ]  # fmt: skip
    assert seen["text"].startswith("Check my chat with Karthik\n\nWhat is meant: Eli's message")
    assert seen["sources"] == {"teams"} and "Eli, the user" in seen["note"]
    assert "Eli wrote it at 10:12." in told.say and told.draft == "I started late."


@pytest.mark.parametrize("specialists", [("communication",), ("task", "communication")])
def test_a_colleagues_question_is_planned_like_the_owners_own(agent, monkeypatch, specialists):
    made = agent(None, plan(*specialists))
    made._note = "\n\nNOTE for the agent"
    asyncio.run(made.ask("Why less hours on 28 December?", []))
    system, *said = agent.supervisor.sent[0]
    assert system["content"].endswith("NOTE for the agent")
    assert said == [{"role": "user", "content": "Why less hours on 28 December?"}]
    if len(specialists) > 1:  # written from several findings
        assert "NOTE for the agent" in agent.writer.sent[0]["content"]


class Models:
    """Gives the prepared replies in turn, and keeps what it was sent."""

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def with_structured_output(self, schema):
        self.schema = schema
        return self

    async def ainvoke(self, messages, config=None):
        self.sent.append(messages)
        reply = self.replies.pop(0)
        lists = ("how", "open", "unsure", "closed", "answered")
        empty = {name: [] for name in lists} | {"has_facts": True}
        known = {k: v for k, v in empty.items() if k in self.schema.model_fields}
        return reply and self.schema(**(known | reply))


def test_the_first_sentence_of_a_report_is_written_after_its_details(monkeypatch):
    """As it happened: it said that nobody had a mail to reply to, and the details named one."""
    said = {"details": "- Mia: one mail", "opening": "One mail came."}
    said |= {"to_act_on": [], "not_answered": []}
    both = {"to_act_on": ["Mia: reply to Acme"], "not_answered": ["Mia: her tasks"]}
    model = Models(said | both, said, None)
    monkeypatch.setattr(pass_on, "chat_model", lambda _: model)
    text = asyncio.run(pass_on.combine(None, "Mails?", [("Mia", "One mail.")]))
    assert text == (
        "**Needs attention**\n- Mia: reply to Acme\n\n**Not answered**\n- Mia: her tasks\n\n"
        "- Mia: one mail"
    )
    assert list(model.schema.model_fields)[0] == "details"
    text = asyncio.run(pass_on.combine(None, "Mails?", [("Mia", "One mail.")]))
    assert text == "One mail came.\n\n- Mia: one mail"
    with pytest.raises(ValueError):  # the answers are then listed as they are
        asyncio.run(pass_on.combine(None, "Mails?", [("Mia", "One mail.")]))


def test_the_check_of_an_answer_knows_whose_work_it_is_about(monkeypatch):
    model = Models(
        {"open": ["- who sent  it", " "], "closed": ["x"], "has_facts": False},
        {"unsure": ["- the date"], "closed": ["the chat"], "answered": ["who sent it"]},
        {"open": ["the date", "the Outlook connector"], "answered": ["who sent it"]},
        {"open": ["the Outlook connector"], "answered": ["who sent it"]},
        {"how": ["Tell me"], "open": ["tell me", "x"], "closed": ["x"], "answered": ["the date"]},
        None,
    )
    question = "Tell me who sent it, x and the date"
    monkeypatch.setattr(pass_on, "chat_model", lambda _: model)
    check = asyncio.run(pass_on.review(None, question, "None found.", own=False))
    assert (check.open, check.facts) == (["who sent it", "x"], False)  # nothing is closed here
    check = asyncio.run(pass_on.review(None, question, "None.", True, ["Teams"], ["mail"]))
    assert (check.open, check.unsure, check.closed) == ([], ["the date"], ["the chat"])
    assert check.answered == ["who sent it"]
    others, own = (sent[0]["content"] for sent in model.sent)
    # What the asker never wrote is not missing, and if nothing else is, all of it stays open.
    check = asyncio.run(pass_on.review(None, question, "A", own=True))
    assert (check.open, check.answered) == (["the date"], [])
    check = asyncio.run(pass_on.review(None, question, "A", own=True))
    assert (check.open, check.answered) == ([question], [])
    # How to get there is no open part, and what is closed is not open as well.
    check = asyncio.run(pass_on.review(None, question, "A", True, ["Teams"]))
    assert (check.open, check.closed, check.answered) == ([], ["x"], ["the date"])
    assert "somebody else" in others and "somebody else" not in own
    assert "not searched: Teams" in own and "could not be read: mail" in own
    assert "not searched" not in others and "These sources could not" not in others
    with pytest.raises(ValueError):
        asyncio.run(pass_on.review(None, "Q", "A", own=True))


@pytest.mark.parametrize("sources", [{"gmail"}, set()])
def test_a_message_of_the_owner_costs_one_call_unless_it_asks_to_look(monkeypatch, sources):
    looked = []

    async def look_up(what, where):
        looked.append((what, where))
        return BotAnswer("It came on Sunday.", failed=["gmail"], looked=["gmail"])

    def go_on(*replies):
        model = Models(*replies)
        monkeypatch.setattr(talk, "chat_model", lambda _: model)
        lines = [Line("assistant", "What do you know?"), Line("owner", "Check my mail")]
        told = asyncio.run(
            talk.go_on(None, "Eli", "Karthik", "When?", lines, "", sources, look_up)
        )
        return told, model.sent

    told, sent = go_on({"say": "Ready.", "draft": "On Monday. "})
    assert (told.say, told.draft, len(sent), looked) == ("Ready.", "On Monday.", 1, [])
    assert [m["role"] for m in sent[0]] == ["system", "user", "assistant", "user"]
    asks = {"say": "I look.", "draft": "", "look_up": "the welcome mail"}
    told, sent = go_on(asks, {"say": "Found.", "draft": "On Sunday.", "look_up": "more"})
    if sources:
        assert looked == [("the welcome mail", {"gmail"})]
        assert "It came on Sunday." in sent[1][1]["content"]
        assert (told.draft, told.failed) == ("On Sunday.", ["gmail"])
    else:
        assert looked == [] and len(sent) == 1


def test_the_owner_is_shown_what_was_found_and_only_where_they_said(monkeypatch):
    looked = []

    def go_on(where, say, answer):
        async def look_up(what, places):
            looked.append(places)
            return answer

        asks = {"say": "Let me check Teams.", "draft": "", "look_up": "28 Dec", "where": where}
        model = Models(asks, {"say": say, "draft": "I left early."})
        monkeypatch.setattr(talk, "chat_model", lambda _: model)
        lines = [Line("owner", "Look in Teams on 28 December")]
        sources = {"erp", "teams"}
        told = asyncio.run(talk.go_on(None, "Eli", "Kim", "Why?", lines, "", sources, look_up))
        assert "never say that you will look" in model.sent[0][0]["content"]
        return told

    found = BotAnswer("Eli wrote: leaving at 4.", looked=["teams"])
    told = go_on(["Teams"], "I took it into the answer.", found)
    assert told.say == (
        "I looked in Teams chats:\nEli wrote: leaving at 4.\n\nI took it into the answer."
    )
    assert told.draft == "I left early."
    # A place it does not have counts as none, and what was not read is not called looked at.
    told = go_on(["the wiki"], "What do you know?", BotAnswer("Let me check Teams.", looked=[]))
    assert told.say == "I could not look anything up this time.\n\nWhat do you know?"
    assert looked == [{"teams"}, {"erp", "teams"}]


def test_only_a_source_that_never_worked_counts_as_failed():
    def used(name, number, **reply):
        call = {"name": name, "args": {}, "id": number}
        return [
            AIMessage("", tool_calls=[call]),
            ToolMessage("text", tool_call_id=number, **reply),
        ]

    messages = [
        *used("gmail_search", "1", artifact=None),
        *used("get_list", "2", status="error"),
        *used("get_list", "3"),
        *used("outlook_search", "4", artifact=[]),
        *used("teams_search_messages", "5", status="error"),
    ]
    assert failed(messages) == ["gmail", "teams"]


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


@pytest.mark.parametrize(
    ("whos", "written", "names", "team"),
    [
        (["them_and_their_team"], ["Kumaresan"], ["Kumaresan"], True),
        (["only_them"], ["Kumaresan"], ["Kumaresan"], False),
        (["whoever_knows"], [], [], False),
        (["all_my_teams"], ["Kumaresan"], [], True),  # the user named nobody, the model did
        (["all_my_teams"] * 2, ["Kumaresan"], [], True),  # one card for all, not one each
    ],
)
def test_who_is_meant_goes_with_the_question_and_leads_are_known(
    agent, whos, written, names, team
):
    questions = [{"questions": ["Working on?"], "names": written, "who": who} for who in whos]
    asked = Plan(assignments=[], needs_followup=False, people=questions)
    people = PretendPeople(ELI_SAID)
    asyncio.run(agent(people, asked).ask("Kumaresans report", [], can_ask_people=True))
    ((item,),) = people.asked
    assert (item.names, item.team) == (names, team)
    assert "nobody else does: Kumaresan S\n" in agent.supervisor.sent[0][0]["content"]


@pytest.mark.parametrize(
    ("message", "history", "names"),
    [
        ("I need a report from my teams", [], []),
        ("Get me Kumarasan's report", [], ["Kumaresan"]),  # as good as written
        ("Ask him for a report", [Message("assistant", "Kumaresan leads it.")], ["Kumaresan"]),
    ],
)
def test_a_lead_the_user_never_named_is_not_the_only_one_asked(agent, message, history, names):
    question = {"questions": ["Working on?"], "names": ["Kumaresan"], "who": "them_and_their_team"}
    asked = Plan(assignments=[], needs_followup=False, people=[question])
    people = PretendPeople(ELI_SAID)
    asyncio.run(agent(people, asked).ask(message, history, can_ask_people=True))
    ((item,),) = people.asked
    assert (item.names, item.team) == (names, True)


@pytest.mark.parametrize("specialists", [(), ("task",)])
def test_a_team_gets_the_message_as_written_and_not_the_parts_of_one_person(agent, specialists):
    """As it happened: later in a chat, all four were sent what was wanted from the first one."""
    questions = ["What did Kumaresan work on?", "What is delayed for Kumaresan?"]
    question = {"questions": questions, "names": [], "who": "all_my_teams"}
    asked = plan(*specialists).model_copy(
        update={"people": Plan(assignments=[], needs_followup=False, people=[question]).people}
    )
    people = PretendPeople(ELI_SAID)
    history = [Message("user", "Hello"), Message("assistant", "Hi.")]
    asyncio.run(agent(people, asked).ask("A report, please", history, can_ask_people=True))
    assert people.asked == [[PeopleQuestion("A report, please", team=True)]]


TWO = [
    {"questions": ["What mails did Kumaresan get?"], "names": ["Kumaresan"]},
    {"questions": ["What mails did Divya get?"], "names": ["Divya"]},
]


def asked_for(agent, message, questions, history=()):
    planned = Plan(assignments=[], needs_followup=False, people=questions)
    people = PretendPeople(ELI_SAID)
    asyncio.run(agent(people, planned).ask(message, list(history), can_ask_people=True))
    return people.asked[0]


@pytest.mark.parametrize("who", ["them_and_their_team", "only_them"])
def test_people_asked_the_same_get_the_message_and_not_the_models_words(agent, who):
    """As it happened: split by the model, one lead was asked for somebody else's mails."""
    message = "Mail summary of Kumaresan and Divya, please"
    (item,) = asked_for(agent, message, [q | {"who": who} for q in TWO])
    assert (item.question, item.names) == (message, ["Kumaresan", "Divya"])
    assert item.team is (who != "only_them")


def test_people_asked_for_different_things_do_not_read_about_each_other(agent):
    other = TWO[1] | {"questions": ["Is Divya on leave?"]}
    first, second = asked_for(agent, "Kumaresans mails, and is Divya away?", [TWO[0], other])
    assert (first.question, second.question) == (*TWO[0]["questions"], *other["questions"])


def test_a_follow_up_to_a_team_takes_the_whole_earlier_message_along(agent):
    """As it happened: only "email conversations from the last 24 hours" was left of the goal."""
    goal = "I need a report from my teams: 1) mails of the last 24 hours, 2) what is delayed"
    history = [Message("user", goal), Message("assistant", "SECRET-1")]
    asked = {"questions": ["Mails?"], "names": [], "who": "all_my_teams", "topic_from": "1",
             "about": ["mails of the last 24 hours"]}  # fmt: skip
    (item,) = asked_for(agent, "Now as one summary", [asked], history)
    assert item.question.startswith("Now as one summary\n\n") and item.question.endswith(goal)
    assert "SECRET-1" not in item.question
    long = [Message("user", "x" * 3990), Message("assistant", "Hm.")]
    (item,) = asked_for(agent, "Now as one summary", [asked], long)
    assert item.question.startswith("Now as one summary\n\n")
    each = for_each(item.question)  # there is still room for it
    assert each.endswith(FOR_EACH) and len(each) <= 4000


def test_several_questions_to_one_person_stay_one_message(agent):
    more = TWO[0] | {"questions": ["Is Kumaresan on leave?"]}
    message = "What mails did Kumaresan get, and is Kumaresan on leave?"
    (item,) = asked_for(agent, message, [TWO[0], more])
    assert (item.question, item.names) == (message, ["Kumaresan"])
    empty = TWO[1] | {"questions": [" "]}  # nothing is asked of them
    (item,) = asked_for(agent, message, [TWO[0], empty])
    assert (item.question, item.names) == (message, ["Kumaresan"])


def test_a_report_never_cuts_what_needs_attention(monkeypatch):
    many = [f"Person {n}: reply" for n in range(30)]
    said = {"details": "All.", "opening": "x", "to_act_on": many, "not_answered": []}
    monkeypatch.setattr(pass_on, "chat_model", lambda _: Models(said))
    text = asyncio.run(pass_on.combine(None, "Mails?", [("Mia", "One.")]))
    assert text.count(": reply") == 30


def test_what_is_open_is_not_lost_as_a_way_to_get_there(monkeypatch):
    reply = {"how": ["what they work on"], "open": ["what they work on"]}
    monkeypatch.setattr(pass_on, "chat_model", lambda _: Models(reply))
    check = asyncio.run(pass_on.review(None, "Say what they work on", "Hm.", own=True))
    assert check.open == ["Say what they work on"]


def test_the_model_always_has_to_say_whether_the_team_is_meant():
    schema = plan_schema(["task"], can_ask_people=True).model_json_schema()
    assert "who" in schema["$defs"]["PlannedAsking"]["required"]
