import asyncio
from contextlib import asynccontextmanager
from datetime import date, timedelta

import anyio
import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.tools import StructuredTool, tool
from langchain_mcp_adapters.interceptors import MCPToolCallRequest
from langgraph.errors import GraphRecursionError
from openai import RateLimitError
from pydantic import ValidationError

from assistant.config import Settings
from assistant.domain.entities.answer import Answer, Message, Progress, TextDelta, TextReset
from assistant.domain.entities.memory import Memory
from assistant.domain.errors import DomainError
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.nodes import specialist, supervise, write
from assistant.infrastructure.agent.nodes.supervise import Plan, plan_schema
from assistant.infrastructure.agent.specialists import SPECIALISTS
from assistant.infrastructure.sources.mcp import McpSources, Objects
from evals.sources import FakeMemory


@tool
def gmail_search(query: str) -> str:
    """Search mail."""
    return "nothing"


@tool
def get_list(doctype: str) -> str:
    """List ERP records."""
    return "nothing"


@tool
def get_current_user() -> str:
    """The ERP user."""
    return "me@example.com"


class FakeGmail:
    connected = True

    def tools(self):
        return [gmail_search]


class FakeMcp:
    configured = ["erp"]

    def __init__(self, offline=False):
        self.asked = []
        self._offline = offline

    @asynccontextmanager
    async def tools(self, source):
        self.asked.append(source)
        if self._offline:
            raise ConnectionError("offline")
        yield [get_current_user, get_list]


class FakeJev:
    def __init__(self, configured=False):
        self.configured = configured

    async def choose(self, question, sources):
        raise TimeoutError("slow")


class FakeSupervisor:
    """Returns the given plans in order, and records what it was sent."""

    def __init__(self, *plans):
        self._plans = list(plans)
        self.sent = []

    def with_structured_output(self, schema):
        return self

    async def ainvoke(self, messages):
        self.sent.append(messages)
        plan = self._plans.pop(0)
        if isinstance(plan, Exception):
            raise plan
        return plan


class FakeSpecialistModel(GenericFakeChatModel):
    """Answers with the names of the tools it was given."""

    def bind_tools(self, tools, **kwargs):
        names = "+".join(t.name for t in tools)
        return FakeSpecialistModel(messages=iter([AIMessage(content=f"Read {names}.")]))


class FakeWriter:
    def __init__(self):
        self.sent = None

    async def astream(self, messages):
        self.sent = messages
        for text in ("Mer", "ged."):
            yield AIMessageChunk(content=text)


def plan(*names, followup=False):
    return Plan(
        assignments=[{"specialist": n, "task": f"check {n}"} for n in names],
        needs_followup=followup,
    )


@pytest.fixture
def ask(monkeypatch):
    def run(*plans, mcp=None, jev=None, memory=None, history=(), can_teach=True):
        agent = run.agent(*plans, mcp=mcp, jev=jev, memory=memory)
        return asyncio.run(agent.ask("status?", list(history), can_teach))

    def agent(*plans, mcp=None, jev=None, memory=None, role=None):
        run.supervisor, run.writer, run.mcp = FakeSupervisor(*plans), FakeWriter(), mcp or FakeMcp()
        monkeypatch.setattr(supervise, "chat_model", lambda _: run.supervisor)
        monkeypatch.setattr(write, "chat_model", lambda _: run.writer)
        monkeypatch.setattr(
            specialist, "chat_model", lambda _: FakeSpecialistModel(messages=iter([]))
        )
        settings = Settings(_env_file=None, openai_api_key="test")
        sources = FakeGmail(), run.mcp, jev or FakeJev()
        return LangGraphAgent(settings, *sources, memory, user_id=FakeMemory.USER, role=role)

    run.agent = agent
    return run


def events_of(agent):
    async def collect():
        return [event async for event in agent.stream("status?", [])]

    return asyncio.run(collect())


def shown_text(events):
    text = ""
    for event in events:
        if isinstance(event, TextReset):
            text = ""
        elif isinstance(event, TextDelta):
            text += event.text
    return text


def test_one_area_uses_only_its_own_tools_and_is_returned_unchanged(ask):
    answer = ask(plan("communication"))
    assert answer.text == "Read gmail_search."
    assert ask.mcp.asked == []
    assert ask.writer.sent is None
    assert answer.warnings == []


def test_the_user_is_looked_up_before_the_task_specialist_starts(ask):
    assert ask(plan("task")).tools_used == ["get_current_user"]


def test_a_follow_up_offers_only_specialists_that_have_not_run(ask):
    ask(plan("task", followup=True), plan("communication"))
    prompt = ask.supervisor.sent[1][0]["content"]
    assert "- communication:" in prompt
    assert "- task:" not in prompt


def test_two_areas_are_merged(ask):
    answer = ask(plan("task", "communication"))
    assert answer.text == "Merged."
    findings = ask.writer.sent[-1]["content"]
    assert "Read get_current_user+get_list." in findings
    assert "Read gmail_search." in findings


def test_follow_up_sees_the_first_findings_and_stops_after_two_rounds(ask):
    answer = ask(plan("task", followup=True), plan("communication", followup=True))
    assert answer.text == "Merged."
    assert len(ask.supervisor.sent) == 2
    assert "Read get_current_user+get_list." in ask.supervisor.sent[1][-1]["content"]


@pytest.mark.parametrize("bad", [ValueError("not JSON"), None, plan("finance", "task")])
def test_unusable_plan_asks_every_specialist(ask, bad):
    answer = ask(bad)
    assert answer.text == "Merged."
    assert answer.warnings == ["Could not choose a specialist, so all of them were asked."]


def test_schema_allows_only_the_offered_specialists():
    with pytest.raises(ValidationError):
        plan_schema(["task"])(
            assignments=[{"specialist": "ERP", "task": "x"}], needs_followup=False
        )


def test_unusable_follow_up_keeps_the_first_findings(ask):
    answer = ask(plan("task", followup=True), None)
    assert answer.text == "Read get_current_user+get_list."
    assert answer.warnings == ["The follow-up could not be planned, so this may be incomplete."]


def test_failed_routing_and_source_still_give_an_answer(ask):
    answer = ask(plan("task", "communication"), mcp=FakeMcp(offline=True), jev=FakeJev(True))
    assert answer.text == "Read gmail_search."
    assert answer.warnings == [
        "Jev routing failed, searched every source: slow",
        "Could not reach erp: offline",
    ]


def test_when_nothing_was_reachable_the_writer_is_told(ask):
    ask(plan("task"), mcp=FakeMcp(offline=True))
    assert "Could not reach erp: offline" in ask.writer.sent[-1]["content"]


def test_a_specialist_that_takes_too_many_steps_becomes_a_warning(ask, monkeypatch):
    class Endless:
        async def astream(self, *_, **__):
            raise GraphRecursionError
            yield

    monkeypatch.setattr(specialist, "create_agent", lambda *_, **__: Endless())
    answer = ask(plan("task"))
    assert answer.text == "Merged."
    assert "too many steps" in answer.warnings[0]


def test_no_specialist_answers_from_the_conversation(ask):
    answer = ask(plan(), history=[Message("assistant", "Long answer.")])
    assert answer.text == "Merged."
    assert answer.tools_used == []
    assert ask.writer.sent[1]["content"] == "Long answer."


def test_openai_errors_are_readable(ask):
    response = httpx.Response(429, request=httpx.Request("POST", "https://api.openai.com"))
    with pytest.raises(DomainError, match="no credits"):
        ask(RateLimitError("You have no credits remaining", response=response, body=None))


def test_a_lone_specialist_streams_the_answer(ask):
    events = events_of(ask.agent(plan("task")))
    assert events[:2] == [Progress("Working out where to look"), Progress("Checking ERP")]
    assert sum(isinstance(e, TextDelta) for e in events) > 1
    assert isinstance(events[-1], Answer)
    assert shown_text(events) == events[-1].text == "Read get_current_user+get_list."


@pytest.mark.parametrize(
    "plans", [[plan("task", "communication")], [plan("task", followup=True), plan("communication")]]
)
def test_with_two_specialists_only_the_merged_answer_streams(ask, plans):
    events = events_of(ask.agent(*plans))
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Mer", "ged."]
    assert Progress("Writing the answer") in events


def test_text_before_a_tool_call_is_taken_back(ask, monkeypatch):
    call = {"name": "get_list", "args": "{}", "id": "1", "index": 0}

    class Thinking:
        async def astream(self, *_, **__):
            yield "messages", (AIMessageChunk(content="Let me look.", id="a"), {})
            yield "messages", (AIMessageChunk(content="", tool_call_chunks=[call], id="a"), {})
            yield "messages", (AIMessageChunk(content="Still the first.", id="a"), {})
            yield "messages", (AIMessageChunk(content="Two tasks.", id="b"), {})
            yield "values", {"messages": [AIMessage(content="Two tasks.")]}

    monkeypatch.setattr(specialist, "create_agent", lambda *_, **__: Thinking())
    events = events_of(ask.agent(plan("task")))
    assert TextReset() in events
    assert shown_text(events) == events[-1].text == "Two tasks."


def test_half_an_answer_is_taken_back_when_the_specialist_fails(ask, monkeypatch):
    class Broken:
        async def astream(self, *_, **__):
            yield "messages", (AIMessageChunk(content="There are", id="a"), {})
            raise GraphRecursionError

    monkeypatch.setattr(specialist, "create_agent", lambda *_, **__: Broken())
    events = events_of(ask.agent(plan("task")))
    assert shown_text(events) == events[-1].text == "Merged."


@pytest.mark.parametrize("how", ["close", "cancel"])
@pytest.mark.parametrize("names", [["task"], ["task", "communication"]])
def test_stopping_ends_the_work_and_closes_the_source(ask, monkeypatch, how, names):
    log = []

    class Slow:
        async def astream(self, *_, **__):
            log.append("working")
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                log.append("stopped")
                raise
            yield

    class Mcp(FakeMcp):
        @asynccontextmanager
        async def tools(self, source):
            try:
                yield [get_list]
            finally:
                log.append("closed")

    monkeypatch.setattr(specialist, "create_agent", lambda *_, **__: Slow())
    agent = ask.agent(plan(*names), mcp=Mcp())

    async def until(entry, times):
        while log.count(entry) < times:
            await asyncio.sleep(0.01)

    async def read_on(events):
        async for _ in events:
            pass

    async def stop_while_working():
        events = agent.stream("status?", [])
        if how == "close":  # the reader goes away between two events
            await anext(events)
            await until("working", len(names))
            await events.aclose()
        else:  # it is waiting for the next one; this is how the web server stops a request
            async with anyio.create_task_group() as group:
                group.start_soon(read_on, events)
                await until("working", len(names))
                group.cancel_scope.cancel()
        await until("stopped", len(names))
        await until("closed", 1)

    asyncio.run(asyncio.wait_for(stop_while_working(), 5))


def test_the_task_specialist_starts_with_the_users_employee_record():
    task = SPECIALISTS["task"]
    ((name, args),) = task.preload_next({"get_current_user": '{"data": {"user": "a@b.c"}}'})
    assert (name, args["doctype"]) == ("get_list", "Employee")
    assert args["filters"] == {"user_id": "a@b.c"}
    assert task.preload_next({}) == task.preload_next({"get_current_user": "failed"}) == []


RULE = Memory("rule", "Paused tasks are not overdue.")
FACT = Memory("fact", "Ravi leads testing.")
PLAYBOOK = Memory("playbook", "1. Check everyone.", "Saturday review", "approving Saturdays")


def teach(action, memory, number="", **plan_values):
    change = {
        "action": action,
        "number": number,
        "kind": memory.kind,
        "title": memory.title,
        "use_when": memory.use_when,
        "text": memory.text,
    }
    return Plan(assignments=[], needs_followup=False, memory=[change], **plan_values)


def kept(memory):
    return [m.text for m in asyncio.run(memory.all())]


def test_what_was_taught_reaches_everyone_who_works_on_the_answer(ask, monkeypatch):
    prompts = []

    class Agent:
        async def astream(self, *_, **__):
            yield "values", {"messages": [AIMessage(content="Done.")]}

    def create(model, tools, system_prompt, middleware):
        prompts.append((system_prompt, middleware[0].run_limit))
        return Agent()

    monkeypatch.setattr(specialist, "create_agent", create)
    memory = FakeMemory((RULE, FACT, PLAYBOOK))
    ask(plan("task", "communication"), memory=memory)
    for prompt in (*(p for p, _ in prompts), ask.writer.sent[0]["content"]):
        assert RULE.text in prompt and FACT.text in prompt
        assert PLAYBOOK.text not in prompt  # not chosen
    assert {limit for _, limit in prompts} == {12}

    prompts.clear()
    chosen = Plan(
        assignments=[{"specialist": "task", "task": "x"}], needs_followup=False, playbook="3"
    )
    assert ask(chosen, memory=memory).playbook == "Saturday review"
    ((prompt, limit),) = prompts
    assert PLAYBOOK.text in prompt
    assert limit == 30


def test_teaching_saves_replaces_and_forgets(ask):
    memory = FakeMemory((FACT,))
    answer = ask(teach("save", RULE), memory=memory)
    assert [(c.action, c.memory.text) for c in answer.learned] == [("saved", RULE.text)]
    assert "saved: rule" in ask.writer.sent[0]["content"]

    corrected = Memory("fact", "John leads testing.")
    (change,) = ask(teach("replace", corrected, "1"), memory=memory).learned
    assert (change.action, change.previous.text) == ("replaced", FACT.text)
    assert change.memory.id == change.previous.id
    assert kept(memory) == [corrected.text, RULE.text]

    ask(teach("forget", corrected, "1"), memory=memory)
    assert kept(memory) == [RULE.text]
    assert ask(teach("forget", corrected, "9"), memory=memory).learned == []


@pytest.mark.parametrize("kind", ["rule", "fact", "playbook"])
def test_knowledge_of_someone_else_stops_the_answer_before_any_model(ask, caplog, kind):
    """If every other lock failed: the answer stops, and the log does not say what it was."""

    class Leaky(FakeMemory):
        async def recall(self, question):
            foreign = Memory(kind, "Their secret.", "Secret", "secrets", "9", "someone-else")
            return [*await self.all(), foreign]

    with pytest.raises(DomainError, match="not yours"):
        ask(plan("task"), memory=Leaky((RULE,)))
    assert (ask.supervisor.sent, ask.writer.sent) == ([], None)
    assert "another identity" in caplog.text and "secret" not in caplog.text.lower()


def test_a_visitor_cannot_teach(ask):
    memory = FakeMemory((FACT,))
    answer = ask(teach("forget", FACT, "1"), memory=memory, can_teach=False)
    assert answer.learned == []
    assert kept(memory) == [FACT.text]
    assert "cannot remember" in ask.writer.sent[0]["content"]


def test_nothing_is_learned_once_other_peoples_text_was_read(ask):
    memory = FakeMemory()
    second = teach("save", FACT)
    second.assignments = plan("communication").assignments
    assert ask(plan("task", followup=True), second, memory=memory).learned == []
    assert kept(memory) == []


def test_the_answer_survives_a_memory_that_fails(ask):
    class Broken(FakeMemory):
        async def recall(self, question):
            raise DomainError("The database is down.")

    answer = ask(plan("task"), memory=Broken())
    assert answer.text.startswith("Read ")
    (warning,) = answer.warnings
    assert "not used for this answer. The database is down." in warning

    class Full(FakeMemory):
        async def add(self, memory):
            raise DomainError("No space.")

    answer = ask(teach("save", FACT), memory=Full())
    assert (answer.learned, answer.warnings) == ([], ["Your memory was not changed. No space."])
    assert "Nothing was saved" in ask.writer.sent[0]["content"]


def test_the_schema_only_offers_what_there_is():
    assert set(plan_schema(["task"]).model_fields) == {"assignments", "needs_followup"}
    offered = plan_schema(["task"], ["2"], can_teach=True)
    assert set(offered.model_fields) == {"assignments", "needs_followup", "playbook", "memory"}
    with pytest.raises(ValidationError):
        offered(assignments=[], needs_followup=False, memory=[], playbook="1")


def test_teaching_a_playbook_does_not_carry_it_out(ask):
    both = teach("save", PLAYBOOK)
    both.assignments = plan("task").assignments
    answer = ask(both, memory=FakeMemory())
    assert [c.memory.title for c in answer.learned] == ["Saturday review"]
    assert answer.tools_used == []
    fact = teach("save", FACT)  # but a fact may come with a question
    fact.assignments = plan("task").assignments
    assert ask(fact, memory=FakeMemory()).tools_used == ["get_current_user"]


def follow_up(kind, *names, schedule=()):
    return Plan(
        assignments=[{"specialist": n, "task": f"check {n}"} for n in names],
        needs_followup=False,
        wants_action=True,
        follow_up=kind,
        schedule=list(schedule),
    )


def run_follow_up(ask, planned, allowed, mcp=None):
    agent = ask.agent(planned, mcp=mcp)
    return asyncio.run(agent.ask("status?", [], can_act=allowed, can_follow_up=allowed))


def test_only_the_right_specialist_can_prepare_a_follow_up(ask):
    watching = run_follow_up(ask, follow_up("watch", "task"), True)
    assert watching.text.endswith("+suggest_actions+suggest_watch.")
    assert "suggest_watch" not in run_follow_up(ask, follow_up("ask", "task"), True).text
    assert "suggest_watch" not in run_follow_up(ask, follow_up("watch", "communication"), True).text
    # Without Teams there is nobody to ask.
    asking = run_follow_up(ask, follow_up("ask", "communication"), True)
    assert asking.text == "Read gmail_search."


def labelled(name, reads):
    return StructuredTool.from_function(
        lambda: "", name=name, description=name, metadata={"readOnlyHint": reads}
    )


ERP = [labelled("get_list", True), labelled("run_report", True), labelled("delete_record", False)]
TEAMS = [labelled("teams_get_messages", True), labelled("teams_send_message", False)]


class LabelledMcp(McpSources):
    """The real choice of tools, without a server behind it. The user ticked two for the ERP."""

    configured = ["erp", "teams"]

    def __init__(self):
        self._settings = Settings(_env_file=None)

    def allowed_erp_tools(self):
        return {"get_list", "delete_record"}

    @asynccontextmanager
    async def _open(self, server, wanted):
        yield [t for t in (TEAMS if server == "teams" else ERP) if wanted(t)]


@pytest.fixture
def opened(monkeypatch):
    monkeypatch.setenv("TOOLS_OPEN", "true")


def tools_of(ask, name, in_chat):
    return run_follow_up(ask, plan(name), in_chat, LabelledMcp()).text


def test_every_tool_is_open_only_in_the_users_own_chat(ask, opened):
    assert tools_of(ask, "task", True) == "Read get_list+run_report+delete_record."
    assert "teams_get_messages+teams_send_message" in tools_of(ask, "communication", True)
    # A colleague's question and a scheduled check run without it.
    assert tools_of(ask, "task", False) == "Read get_list+run_report."
    elsewhere = tools_of(ask, "communication", False)
    assert "teams_get_messages" in elsewhere and "teams_send_message" not in elsewhere


def test_with_the_tools_closed_only_what_reads_and_was_ticked_is_given(ask):
    assert tools_of(ask, "task", True) == "Read get_list."
    assert "teams_send_message" not in tools_of(ask, "communication", True)


def test_an_open_chat_needs_no_card_but_a_check_still_does(ask, opened):
    approving = follow_up("", "task")
    assert "suggest_actions" not in run_follow_up(ask, approving, True, LabelledMcp()).text
    agent = ask.agent(approving, mcp=LabelledMcp())
    checked = asyncio.run(agent.ask("status?", [], can_act=True))  # as RunJobs asks
    assert checked.text == "Read get_list+run_report+suggest_actions."


def test_what_is_told_to_the_models_fits_what_they_can_do(ask, opened, monkeypatch):
    def told(in_chat):
        run_follow_up(ask, plan(), in_chat, LabelledMcp())
        return ask.supervisor.sent[0][0]["content"], ask.writer.sent[0]["content"]

    supervisor, writer = told(True)
    assert "change_now" in supervisor and "wants_action" not in supervisor
    assert "was done at once" in writer and "You cannot change or send" not in writer
    supervisor, writer = told(False)
    assert "change_now" not in supervisor and "You cannot change or send" in writer
    monkeypatch.setenv("TOOLS_OPEN", "false")
    supervisor, writer = told(True)
    assert "change_now" not in supervisor and "wants_action" in supervisor
    assert "change_now" in plan_schema(["task"], open_=True).model_fields
    assert "change_now" not in plan_schema(["task"]).model_fields


def test_what_gemini_gives_as_text_reaches_the_server_as_an_object():
    kinds = {
        "values": {"type": "object"},
        "rows": {"anyOf": [{"type": "array"}, {"type": "null"}]},
        "text": {"type": "string"},
        "either": {"type": ["string", "object"]},
    }
    made = labelled("update", False).model_copy(
        update={"args_schema": {"type": "object", "properties": kinds}}
    )
    objects = Objects()
    objects.learn([made])

    async def call(request):
        return request.args

    def sent(name="update", **args):
        request = MCPToolCallRequest(name=name, args=args, server_name="")
        return asyncio.run(objects(request, call))

    one = '{"a": 1}'
    assert sent(values=one, rows="[1]", text=one, either=one) == {
        "values": {"a": 1}, "rows": [1], "text": one, "either": one,
    }  # fmt: skip
    assert sent(values={"a": 1}) == {"values": {"a": 1}}
    assert sent(values="no") == {"values": "no"}
    assert sent("unknown", values=one) == {"values": one}


def planned_job(**changes):
    values = {
        "topic": "Birthday wishes",
        "request": "Did anyone in .NET Team wish me?",
        "every_minutes": 60,
        "cron": [],
        "timing": "",
        "until": "",
        "report": "new",
    }
    return {**values, **changes}


def test_nobody_else_can_prepare_one(ask):
    assert "suggest" not in run_follow_up(ask, follow_up("watch", "task"), False).text
    assert run_follow_up(ask, follow_up("schedule", schedule=[planned_job()]), False).jobs == []
    fields = set(plan_schema(["task"], can_act=True).model_fields)
    assert not fields & {"follow_up", "schedule"}


def test_any_request_can_become_a_job_and_is_not_carried_out_now(ask):
    until = f"{date.today() + timedelta(days=1)}T23:59"
    planned = follow_up("schedule", "communication", schedule=[planned_job(until=until)])
    answer = run_follow_up(ask, planned, True)
    (job,) = answer.jobs
    assert (job.title, job.details.every, job.details.report) == ("Birthday wishes", 60, "new")
    assert f"{job.details.until:%Y-%m-%dT%H:%M}" == until
    assert (answer.tools_used, answer.actions, answer.warnings) == ([], [], [])
    prompt = ask.writer.sent[0]["content"]
    assert "Birthday wishes, every hour, until" in prompt
    assert "Did anyone in .NET Team wish me?" in prompt


def test_fixed_times_and_missing_or_impossible_ones(ask):
    weekly = planned_job(every_minutes=0, cron=["0 10 * * 1"], timing="every Monday at 10")
    answer = run_follow_up(ask, follow_up("schedule", schedule=[weekly]), True)
    assert (answer.jobs[0].details.cron, answer.jobs[0].details.until) == (["0 10 * * 1"], None)
    answer = run_follow_up(ask, follow_up("schedule"), True)
    assert (answer.jobs, answer.warnings) == ([], [])  # the answer asks for the time
    for wrong in ({"cron": ["at ten"]}, {"until": "tonight"}, {"until": "2020-01-01T10:00"}):
        answer = run_follow_up(ask, follow_up("schedule", schedule=[planned_job(**wrong)]), True)
        assert answer.jobs == []
        assert "It was not prepared." in answer.warnings[0]


@pytest.mark.parametrize(
    ("role", "said"),
    [("tl", "a Team Lead"), ("employee", "a team member"), ("", "someone at a company")],
)
def test_the_assistant_knows_whom_it_works_for(ask, role, said):
    """The chart is asked for every question, so a new role counts from the next one on."""
    now = {"role": "ceo"}

    async def on_the_chart():
        return now["role"]

    agent = ask.agent(plan(), role=on_the_chart)
    now["role"] = role
    asyncio.run(agent.ask("hello", []))
    prompt = ask.writer.sent[0]["content"]
    assert f"assistant for {said}" in prompt
    assert "CEO" not in prompt
