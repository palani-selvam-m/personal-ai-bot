"""What is recorded of the app's work: everything that ran, and nothing that was said."""

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.tools import ToolException, tool
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from assistant.application import tracing
from assistant.application.ports.requests import Reply
from assistant.application.tracing import TraceNumber, Tracer, step
from assistant.application.use_cases.ask_agent import AskAgent
from assistant.application.use_cases.orchestrator import Orchestrator
from assistant.application.use_cases.run_jobs import RunJobs
from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.entities.answer import Answer
from assistant.domain.entities.trace import Trace
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import RequestType, Sharing
from assistant.domain.policies.prices import _price, cost
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.nodes import specialist, supervise, write
from assistant.infrastructure.models.chat import Paced
from assistant.infrastructure.observability.langfuse import Langfuse
from assistant.infrastructure.observability.writer import TraceWriter
from assistant.infrastructure.sources.mcp import CALLS
from assistant.interfaces.http.app import create_app
from tests.unit.company import ELI, ID, KARTHIK, KUMARESAN, RAJ
from tests.unit.test_agent_graph import FakeJev, plan
from tests.unit.test_colleagues import World
from tests.unit.test_requests import TEAMS, Company, waiting_question

HERE = ("127.0.0.1", 5000)
SECRET = "Zanzibar"  # in every text of the pretend work
NOW = datetime(2026, 12, 30, tzinfo=UTC)
MODEL = "gemini-3.5-flash-lite"


class Sink:
    def __init__(self):
        self.started, self.traces = [], []

    def begun(self, trace):
        self.started.append(trace)

    def ended(self, trace, steps):
        self.traces.append((trace, steps))

    @property
    def only(self):
        (found,) = self.traces
        return found


# Prices


def test_cost_counts_cached_and_thinking_tokens_once():
    # 1,000 of 5,000 cached: 4,000 x 0.30 + 1,000 x 0.03 + 940 x 2.50, for a million
    assert cost(MODEL, NOW, 5000, 940, 1000) == Decimal("0.00358")
    assert cost(f"models/{MODEL}", NOW, 5200, 940) == Decimal("0.00391")
    assert cost("gpt-6-luna", NOW, 1_000_000, 1_000_000) == Decimal("0.60")


def test_what_has_no_price_is_unknown_and_not_free():
    assert cost("somebody-elses", NOW, 10, 10) is None
    assert cost(MODEL, NOW, None, None) is None


def test_a_new_price_counts_from_its_date():
    prices = [_price("m", "2026-01-01", "1", "1", "1"), _price("m", "2027-01-01", "2", "2", "2")]
    assert cost("m", NOW, 1_000_000, 0, None, prices) == 1
    assert cost("m", NOW + timedelta(days=3), 1_000_000, 0, None, prices) == 2


# A whole question


class PretendModel(BaseChatModel):
    """Answers with the given messages in turn, and says how many tokens it used."""

    replies: list
    fails: str = ""

    @property
    def _llm_type(self):
        return "pretend"

    def _get_ls_params(self, stop=None, **kwargs):
        return {"ls_provider": "google_genai", "ls_model_name": MODEL, "ls_model_type": "chat"}

    def bind_tools(self, tools, **kwargs):
        return self

    def _next(self):
        if self.fails:
            raise ValueError(self.fails)
        return self.replies.pop(0)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=self._next())])

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        reply = self._next()
        words = str(reply.content).split(" ") if reply.content else [""]
        for i, word in enumerate(words):
            await asyncio.sleep(0.01)
            last = i == len(words) - 1
            chunk = AIMessageChunk(
                content=word,
                tool_calls=reply.tool_calls if last else [],
                usage_metadata=reply.usage_metadata if last else None,
            )
            made = ChatGenerationChunk(message=chunk)
            if run_manager:
                await run_manager.on_llm_new_token(word, chunk=made)
            yield made


def said(text, used=(100, 10), calls=()):
    return AIMessage(
        content=text,
        tool_calls=[{"name": n, "args": a, "id": n} for n, a in calls],
        usage_metadata={
            "input_tokens": used[0],
            "output_tokens": used[1],
            "total_tokens": sum(used),
            "input_token_details": {"cache_read": 20},
            "output_token_details": {"reasoning": 4},
        },
    )


def tool_that(fails=False):
    @tool
    def get_list(doctype: str) -> str:
        """List ERP records."""
        if fails:
            raise ToolException(f"{SECRET} is not a doctype")
        return f"{SECRET} record"

    get_list.handle_tool_error = True
    get_list.callbacks = [CALLS]  # as McpSources does, on top of what the graph attaches
    return get_list


@tool
def gmail_search(query: str) -> str:
    """Search mail."""
    return f"{SECRET} mail"


class Mail:
    connected = True

    def tools(self):
        return [gmail_search]


class Erp:
    configured = ["erp"]

    def __init__(self, fails=False):
        self._fails = fails

    @asynccontextmanager
    async def tools(self, source):
        yield [tool_that(self._fails)]


@pytest.fixture
def world(monkeypatch):
    """Two specialists at once, each with a lookup, and a writer."""

    def build(erp=None, writer=None):
        decided = plan("task", "communication")
        planned = {**decided.model_dump(), "assignments": [
            {"specialist": n, "task": f"check {SECRET}"} for n in ("task", "communication")
        ]}  # fmt: skip
        supervisor = PretendModel(replies=[said("", (1700, 200), [("Plan", planned)])])
        monkeypatch.setattr(supervise, "chat_model", lambda _: supervisor)
        working = iter(
            PretendModel(replies=[said("", (300, 20), [call]), said(f"{SECRET} found", (500, 60))])
            for call in (
                ("get_list", {"doctype": SECRET}),
                ("gmail_search", {"query": SECRET}),
            )
        )
        monkeypatch.setattr(specialist, "chat_model", lambda _: next(working))
        final = writer or PretendModel(replies=[said(f"All about {SECRET} now", (900, 440))])
        monkeypatch.setattr(write, "chat_model", lambda _: final)
        settings = Settings(_env_file=None, openai_api_key="test")
        agent = LangGraphAgent(settings, Mail(), erp or Erp(), FakeJev())
        sink = Sink()
        return AskAgent(agent, tracer=Tracer(sink, ID[KARTHIK])), sink

    return build


def streamed(ask):
    async def run():
        # As the web server does it: each event is asked for in a task of its own.
        events = ask.stream(f"How is {SECRET}?", [], "7b1b3f7e-0000-4000-8000-000000000001")
        found = []
        while True:
            try:
                found.append(await asyncio.create_task(anext(events)))
            except StopAsyncIteration:
                return found

    return asyncio.run(run())


def shape(trace, steps):
    """Every step as "parent/name"."""
    names = {s.id: s.name for s in steps} | {"": "trace"}
    return sorted(f"{names[s.parent_id]}/{s.kind}:{s.name}" for s in steps)


WHOLE = sorted(
    [
        "trace/stage:route",
        "trace/stage:recall",
        "trace/stage:supervise",
        "supervise/ai:chat",
        "trace/agent:task",
        "task/ai:chat",
        "task/ai:chat",
        "task/tool:get_list",
        "trace/agent:communication",
        "communication/ai:chat",
        "communication/ai:chat",
        "communication/tool:gmail_search",
        "trace/stage:write",
        "write/ai:chat",
        "trace/stage:save",
    ]
)


def test_every_step_of_a_question_is_there_once_and_adds_up(world):
    ask, sink = world()
    events = streamed(ask)
    assert isinstance(events[-1], Answer) and SECRET in events[-1].text
    trace, steps = sink.only
    assert shape(trace, steps) == WHOLE
    assert (trace.kind, trace.status, trace.user_id) == ("question", "done", ID[KARTHIK])
    assert [t.id for t in sink.started] == [trace.id] and sink.started[0].status == "running"
    assert {s.status for s in steps} == {"done"} and {s.trace_id for s in steps} == {trace.id}

    calls = [s for s in steps if s.kind == "ai"]
    assert (trace.ai_calls, trace.input_tokens, trace.output_tokens) == (6, 4200, 800)
    assert trace.cost == sum(s.cost for s in calls) and trace.unpriced == 0
    # 4,200 in, of which 6 x 20 cached, and 800 out
    assert trace.cost == Decimal("0.0032276")
    assert {(s.provider, s.model, s.cached_tokens, s.thinking_tokens) for s in calls} == {
        ("google_genai", MODEL, 20, 4)
    }
    writer = calls[-1]
    assert 0 < writer.first_words < writer.seconds <= trace.seconds


def test_asking_without_streaming_records_the_same(world):
    ask, sink = world()
    asyncio.run(ask("status?", []))
    assert shape(*sink.only) == WHOLE


@pytest.mark.parametrize("trouble", ["none", "tool", "model"])
def test_no_text_is_recorded_or_sent(world, trouble):
    """Whatever goes wrong: errors too often repeat what they were given."""
    broken = PretendModel(replies=[], fails=f"{SECRET} was refused")
    failing = broken if trouble == "model" else None
    ask, sink = world(erp=Erp(trouble == "tool"), writer=failing)
    if trouble == "model":
        with pytest.raises(ValueError):
            streamed(ask)
    else:
        streamed(ask)
    trace, steps = sink.only
    assert SECRET not in repr((trace, steps))
    exporter = InMemorySpanExporter()
    langfuse = Langfuse(Settings(_env_file=None), lambda: b"key", exporter)
    assert asyncio.run(langfuse.send(trace, steps))
    sent = "".join(span.to_json() for span in exporter.get_finished_spans())
    assert len(exporter.get_finished_spans()) == len(steps) + 1
    for hidden in (SECRET, ID[KARTHIK], KARTHIK, KARTHIK.split("@")[0]):
        assert hidden not in sent
    if trouble == "tool":
        (failed,) = [s for s in steps if s.status == "failed"]
        assert (failed.name, failed.error) == ("get_list", "ToolError")
    if trouble == "model":
        assert (trace.status, trace.error) == ("failed", "ValueError")
        assert [s.name for s in steps if s.status == "failed"] == ["write", "chat"]


def test_langfuse_gets_the_same_tree_times_tokens_and_cost(world):
    ask, sink = world()
    streamed(ask)
    trace, steps = sink.only
    exporter = InMemorySpanExporter()
    langfuse = Langfuse(Settings(_env_file=None), lambda: b"key", exporter)
    asyncio.run(langfuse.send(trace, steps))
    root, *rest = exporter.get_finished_spans()
    assert root.parent is None and f"{root.context.trace_id:032x}" == trace.id
    assert root.attributes["user.id"] == langfuse.person(ID[KARTHIK])
    ids = {f"{s.context.span_id:016x}": s for s in (root, *rest)}
    assert all(f"{s.parent.span_id:016x}" in ids for s in rest)
    call = next(s for s in steps if s.kind == "ai" and s.input_tokens == 900)
    span = ids[call.id]
    assert span.end_time - span.start_time == pytest.approx(call.seconds * 1e9, abs=1000)
    # Langfuse adds these up, so nothing may be in two of them.
    used = json.loads(span.attributes["langfuse.observation.usage_details"])
    assert used.pop("total") == sum(used.values()) == 1340
    paid = json.loads(span.attributes["langfuse.observation.cost_details"])["total"]
    assert paid == pytest.approx(float(call.cost))


def test_an_answer_that_is_stopped_is_recorded_as_stopped(world):
    ask, sink = world()

    async def run():
        events = ask.stream("status?", [])
        await anext(events)
        await events.aclose()

    asyncio.run(run())
    trace, steps = sink.only
    assert trace.status == "stopped"
    assert "running" not in {s.status for s in steps}


# Other people, and work that begins later


def test_a_colleagues_assistant_works_in_the_askers_trace_on_its_own_account(tmp_path):
    company, sink = Company(tmp_path), Sink()
    tracer = Tracer(sink)
    company.container.orchestrator = Orchestrator(
        company.org, company.store, company.bots, tracer=tracer
    )
    company.app = create_app(company.container)

    async def run():
        for topic in RequestType:
            await company.store.save_sharing(ID[ELI], topic, Sharing.ALLOW)
        with tracer.of(ID[KUMARESAN]).trace("question", "chat"):
            return await company.network.ask(ID[KUMARESAN], company.store.bot(ELI), "Is it late?")

    assert asyncio.run(run()).state == "answered"
    trace, steps = sink.only
    (theirs,) = [s for s in steps if s.kind == "colleague"]
    assert (trace.user_id, theirs.user_id) == (ID[KUMARESAN], ID[ELI])


def test_a_draft_and_its_answer_point_back_to_the_question(tmp_path):
    company, sink = Company(tmp_path), Sink()
    tracer = Tracer(sink)
    company.container.orchestrator = Orchestrator(
        company.org, company.store, company.bots, tracer=tracer
    )
    company.app = create_app(company.container)

    async def run():
        with tracer.of(ID[KARTHIK]).trace("question", "chat") as asked:
            reply = await waiting_question(company, topics=(TEAMS,))
        await asyncio.gather(*company.container.orchestrator._drafts)
        await company.container.orchestrator.decide(ID[ELI], reply.request_id, True, "Yes.")
        return asked.id

    asked = asyncio.run(run())
    later = {t.kind: t for t, _ in sink.traces if t.id != asked}
    assert set(later) == {"draft", "answer"}
    assert {t.cause for t in later.values()} == {asked}
    assert {t.user_id for t in later.values()} == {ID[ELI]}


def test_a_follow_up_is_recorded_only_when_something_came_of_it():
    async def run():
        sink = Sink()
        world = World(Reply("waiting"), Reply("waiting"), Reply("answered", SECRET))
        world.run = RunJobs(
            world.jobs, None, None, None, None, world.chats, world.now.tzinfo,
            world.ask_owner, world.withdraw, Tracer(sink, ID[KARTHIK]),
        )  # fmt: skip
        job = await world.start()
        world.jobs.kept = {k: replace(j, trace="a" * 32) for k, j in world.jobs.kept.items()}
        await world.go_on(job)
        return sink

    trace, _ = asyncio.run(run()).only
    assert (trace.kind, trace.name, trace.cause) == ("follow_up", "colleague", "a" * 32)


# The parts


def test_without_a_trace_or_a_sink_nothing_happens():
    with step("tool", "x"):
        assert tracing.current() == tracing.origin() == ""
    with Tracer().trace("question", "chat"), step("tool", "x"):
        assert tracing.current() == ""


def test_the_wait_for_our_own_limit_is_told_apart():
    sink, pace = Sink(), Paced(requests_per_second=20, check_every_n_seconds=0.01)

    async def run():
        with Tracer(sink).trace("question", "chat"):
            made = tracing.start("ai", "chat")
            await pace.aacquire()
            tracing.finish(made)

    asyncio.run(run())
    (made,) = sink.only[1]
    assert 0.03 < made.waited <= made.seconds


def test_log_lines_carry_the_trace(caplog):
    log, number = logging.getLogger("assistant"), TraceNumber()
    log.addFilter(number)
    try:
        with caplog.at_level(logging.WARNING), Tracer(Sink()).trace("question", "chat") as running:
            log.warning("Failed: %s", "x")
    finally:
        log.removeFilter(number)
    assert caplog.messages == [f"Failed: x (trace {running.id})"]


# Saving


class PretendTraces:
    configured = True

    def __init__(self, fails=False, slow=0):
        self.saved, self.fails, self.slow = [], fails, slow

    async def interrupted(self):
        pass

    clean = interrupted

    async def save(self, traces):
        await asyncio.sleep(self.slow)
        if self.fails:
            raise DomainError("away")
        self.saved += traces


def finished(calls=1):
    return Trace("a" * 32, "question", "chat", NOW, status="done", ai_calls=calls)


@pytest.mark.parametrize("trouble", [{"fails": True}, {"slow": 60}])
def test_storage_that_is_away_or_slow_holds_nothing_up(trouble, monkeypatch):
    monkeypatch.setattr("assistant.infrastructure.observability.writer.CLOSING", 0.2)
    monkeypatch.setattr("assistant.infrastructure.observability.writer.MAX_WAITING", 5)

    async def run():
        writer = TraceWriter(PretendTraces(**trouble), Langfuse(Settings(_env_file=None), bytes))
        writer.open()
        began = time.monotonic()
        for _ in range(8):
            writer.ended(finished(), [])
        assert time.monotonic() - began < 0.1
        await asyncio.sleep(0.05)
        assert writer.lost == 3
        await writer.close()
        return time.monotonic() - began

    assert asyncio.run(run()) < 1


def test_only_work_with_ai_goes_to_langfuse_and_it_may_be_away():
    async def run():
        store, exporter = PretendTraces(), InMemorySpanExporter()
        writer = TraceWriter(store, Langfuse(Settings(_env_file=None), lambda: b"k", exporter))
        writer.ended(finished(), [])  # not open yet
        writer.open()
        writer.begun(finished())
        writer.ended(finished(calls=0), [])
        writer.ended(finished(), [])
        await writer.close()
        return store.saved, exporter.get_finished_spans()

    saved, sent = asyncio.run(run())
    assert (len(saved), len(sent)) == (3, 1)

    class Away:
        def export(self, spans):
            raise ConnectionError(SECRET)

    langfuse = Langfuse(Settings(_env_file=None), lambda: b"k", Away())
    assert asyncio.run(langfuse.send(finished(), [])) is False


# Who may see it, and the sign-ins


class Listing(PretendTraces):
    async def list(self, days, **wanted):
        return [{"id": str(n)} for n in range(51)]


@pytest.mark.parametrize(
    ("admins", "user", "status"),
    [("*", RAJ, 200), ("", RAJ, 403), (f"*, {RAJ}", ELI, 200), (RAJ, RAJ, 200), (RAJ, ELI, 403)],
)
def test_only_listed_people_see_the_activity(tmp_path, vault, admins, user, status):
    settings = Settings(
        _env_file=None, data_dir=tmp_path, onboarding_enabled=True, admin_emails=admins
    )
    container = build_container(settings)
    container.traces = Listing()
    user_id = vault.join(user)
    client = TestClient(create_app(container), base_url="http://localhost", client=HERE)
    assert client.get("/api/activity/requests").status_code == 401
    client.cookies.set("tl_session", container.sessions.create(user_id))
    reply = client.get("/api/activity/requests")
    assert reply.status_code == status
    assert client.get("/api/auth/me").json()["may_see_activity"] is (status == 200)
    if status == 200:
        assert len(reply.json()["items"]) == 50 and reply.json()["more"]


def test_the_dashboard_is_for_administrators_and_names_people_for_langfuse(tmp_path, vault):
    settings = Settings(
        _env_file=None, data_dir=tmp_path, onboarding_enabled=True, admin_emails=RAJ
    )
    container = build_container(settings)
    container.traces = Listing()

    class Found:
        async def read(self, name):
            return {"range": name, "people": [{"user_id": "1"}]}

    container.dashboard = Found()
    client = TestClient(create_app(container), base_url="http://localhost", client=HERE)
    assert client.get("/api/activity/dashboard").status_code == 401
    client.cookies.set("tl_session", container.sessions.create(vault.join(ELI)))
    assert client.get("/api/activity/dashboard").status_code == 403
    client.cookies.set("tl_session", container.sessions.create(vault.join(RAJ)))
    found = client.get("/api/activity/dashboard?range=7d").json()
    assert (found["range"], found["lost"]) == ("7d", 0) and found["people"][0]["code"]
    assert client.get("/api/activity/dashboard?range=1y").status_code == 422
    for wrong in ("since=yesterday", "since=2027-01-02T10:00:00", "status=odd"):
        assert client.get(f"/api/activity/requests?{wrong}").status_code == 422


def test_sign_ins_connections_and_failures_are_recorded(tmp_path, vault):
    settings = Settings(_env_file=None, data_dir=tmp_path, onboarding_enabled=True)
    container, sink = build_container(settings), Sink()
    container.tracer = Tracer(sink)
    user_id = vault.join(RAJ)
    client = TestClient(create_app(container), base_url="http://localhost", client=HERE)
    client.get(f"/api/connections/gmail/callback?error={SECRET}", follow_redirects=False)
    client.cookies.set("tl_session", container.sessions.create(user_id))
    client.delete("/api/connections/gmail")
    client.post("/api/auth/logout")
    found = [(t.kind, t.name, t.status, t.error, t.user_id) for t, _ in sink.traces]
    assert found == [
        ("connect", "gmail", "failed", "NotCompleted", ""),
        ("disconnect", "gmail", "done", "", user_id),
        ("sign_out", "app", "done", "", user_id),
    ]
    assert SECRET not in repr(sink.traces)
