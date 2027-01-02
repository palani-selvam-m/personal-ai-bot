import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from assistant.application import tracing
from assistant.application.ports.changes import RulesPort
from assistant.application.ports.memory import MemoryPort
from assistant.application.use_cases.ask_people import AskPeople
from assistant.config import Settings
from assistant.domain.entities.answer import Answer, AnswerEvent, Message
from assistant.domain.entities.note import Note
from assistant.domain.errors import Busy, DomainError
from assistant.domain.policies.access import Sharing
from assistant.domain.policies.control import rules_from
from assistant.infrastructure.agent.nodes.colleagues import COLLEAGUE, ColleaguesNode
from assistant.infrastructure.agent.nodes.recall import RecallNode
from assistant.infrastructure.agent.nodes.remember import RememberNode
from assistant.infrastructure.agent.nodes.route import RouteNode
from assistant.infrastructure.agent.nodes.specialist import SpecialistNode
from assistant.infrastructure.agent.nodes.supervise import SuperviseNode
from assistant.infrastructure.agent.nodes.understand import UnderstandNode
from assistant.infrastructure.agent.nodes.write import WriteNode
from assistant.infrastructure.agent.sources import MAX_SOURCES
from assistant.infrastructure.agent.state import AgentState
from assistant.infrastructure.models.chat import MODEL_ERRORS, UNAVAILABLE, missing_key, problem
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.observability.langchain import CALLS
from assistant.infrastructure.sources.gmail import Gmail
from assistant.infrastructure.sources.mcp import McpSources
from assistant.infrastructure.sources.microsoft import Outlook
from assistant.infrastructure.sources.own_data import NAME as AUTOBOT
from assistant.infrastructure.sources.own_data import OwnMcp


def delegate(state: AgentState) -> list[Send] | str:
    """Starts every assigned specialist, and the saving of what was taught, at the same time."""
    assignments = state["assignments"]
    people = state.get("people") if not state.get("findings") else []
    tell = state.get("tell") if not state.get("findings") else []
    shared = {
        key: state[key]
        for key in (
            "messages",
            "role",
            "note",
            "connected",
            "chosen",
            "memories",
            "playbook",
            "wants_action",
            "rules",
            "change_now",
            "follow_up",
            "contact",
        )
    }
    shared |= {key: state.get(key, []) for key in ("leans_on", "noted")}
    shared["contact_until"] = state.get("contact_until")
    # As in `write`: a lone finding is the answer.
    shared["is_answer"] = (
        len(assignments) == 1
        and not state["needs_followup"]
        and not state.get("findings")
        and not people
        and not tell
        and not state.get("ask_later")
        and not state.get("unclear")
    )
    work = [Send("specialist", {**shared, "assignment": item}) for item in assignments]
    if state["to_remember"]:
        work.append(Send("remember", {"to_remember": state["to_remember"]}))
    if people or tell:
        work.append(Send("colleagues", {"people": people, "tell": tell}))
    return work or after_work(state)


def after_work(state: AgentState) -> str:
    """People are asked last, so that only what the user's own sources do not tell goes to them."""
    if state["needs_followup"]:
        return "supervise"
    return "colleagues" if state.get("ask_later") else "write"


def understood(state: AgentState) -> list[str]:
    """If it is not clear what the user means, nothing is looked for, and they are asked."""
    return ["write"] if state.get("unclear") else ["route", "recall"]


def recorded(name: str, node: Callable[[Any], Awaitable[AgentState]]) -> Callable:
    """The node as a step of the trace, so that what it does is found below it."""

    async def run(state: Mapping[str, Any]) -> AgentState:
        assigned = state.get("assignment") if name == "specialist" else None
        kind, called = ("agent", assigned["specialist"]) if assigned else ("stage", name)
        with tracing.step(kind, called):
            return await node(state)

    return run


class LangGraphAgent:
    def __init__(
        self,
        settings: Settings,
        gmail: Gmail,
        mcp: McpSources,
        jev: JevRouter,
        memory: MemoryPort | None = None,
        outlook: Outlook | None = None,
        ask_people: AskPeople | None = None,
        user_id: str = "",
        role: Callable[[], Awaitable[str]] | None = None,
        note: str = "",
        own: OwnMcp | None = None,  # never when it answers somebody else
        rules: RulesPort | None = None,  # the same: without them it can only read
        understands: bool = False,  # only in the user's own chat: it can ask back
    ) -> None:
        self._settings = settings
        self._gmail = gmail
        self._mcp = mcp
        self._outlook = outlook
        self._ask_people = ask_people
        self._role = role
        self._note = note
        self._own = own
        self._rules = rules
        self._runs: set[asyncio.Task] = set()

        builder = StateGraph(AgentState)

        def add(name: str, node: Callable[[Any], Awaitable[AgentState]]) -> None:
            builder.add_node(name, recorded(name, node))

        add("route", RouteNode(jev))
        add("recall", RecallNode(memory, user_id))
        add("remember", RememberNode(memory))
        add("supervise", SuperviseNode(settings))
        add("specialist", SpecialistNode(settings, gmail, mcp, outlook, ask_people, own))
        add("colleagues", ColleaguesNode(settings, ask_people))
        add("write", WriteNode(settings))
        # Neither needs the other, so they run at the same time.
        if understands:
            add("understand", UnderstandNode(settings, user_id))
            builder.add_edge(START, "understand")
            builder.add_conditional_edges("understand", understood, ["route", "recall", "write"])
        else:
            builder.add_edge(START, "route")
            builder.add_edge(START, "recall")
        builder.add_edge(["route", "recall"], "supervise")
        builder.add_conditional_edges(
            "supervise", delegate, ["specialist", "remember", "colleagues", "write"]
        )
        for work in ("specialist", "remember", "colleagues"):
            builder.add_conditional_edges(work, after_work, ["supervise", "colleagues", "write"])
        builder.add_edge("write", END)
        self._graph = builder.compile()

    async def ask(
        self,
        question: str,
        history: list[Message],
        can_teach: bool = False,
        can_act: bool = False,
        can_follow_up: bool = False,
        can_ask_people: bool = False,
        mentions: Sequence[str] = (),
        notes: Sequence[Note] = (),
    ) -> Answer:
        events = self.stream(
            question, history, can_teach, can_act, can_follow_up, can_ask_people, mentions, notes
        )
        async with aclosing(events):
            async for event in events:
                if isinstance(event, Answer):
                    return event
        raise RuntimeError("Autobot couldn't generate an answer. Please try again.")

    async def stream(
        self,
        question: str,
        history: list[Message],
        can_teach: bool = False,
        can_act: bool = False,
        can_follow_up: bool = False,
        can_ask_people: bool = False,
        mentions: Sequence[str] = (),
        notes: Sequence[Note] = (),
    ) -> AsyncGenerator[AnswerEvent, None]:
        if missing := missing_key(self._settings):
            raise DomainError(f"Set {missing} in .env.")

        connected = (["gmail"] if self._gmail.connected else []) + self._mcp.configured
        if self._outlook and self._outlook.connected:
            connected.append("outlook")
        if not connected:
            raise DomainError("No apps connected yet.")
        if self._own:
            connected.append(AUTOBOT)
        unseen = await self._own.unseen_messages() if self._own else 0

        messages = [{"role": m.role, "content": m.content} for m in history]
        messages.append({"role": "user", "content": question})
        state = {"messages": messages, "connected": connected, "can_teach": can_teach}
        state["unseen"] = unseen
        state["notes"] = list(notes)
        state["role"] = await self._role() if self._role else ""
        state["note"] = self._note
        state["change_now"] = False
        # Follow-ups are only offered in the user's own chat, never to a check or a colleague.
        state |= {"rules": {}, "can_act": can_act, "can_follow_up": can_follow_up}
        if self._rules and (can_act or can_follow_up):
            state |= await self._controlled(can_act, can_follow_up)
        ask_people = self._ask_people if can_ask_people else None
        state["can_ask_people"] = bool(ask_people and await ask_people.available())
        if state["can_ask_people"]:
            state["leads"] = await ask_people.leads()
        if mentions and state["can_ask_people"]:
            state["mentioned"] = await ask_people.mentioned(mentions)
        try:
            async with aclosing(self._parts(state)) as parts:
                async for mode, part in parts:
                    if mode == "custom":
                        yield part
                    else:
                        state = part
        except MODEL_ERRORS as error:
            logging.getLogger("assistant").warning("The model failed: %s", type(error).__name__)
            kind = Busy if isinstance(error, UNAVAILABLE) else DomainError
            raise kind(problem(error)) from error
        # What others were asked comes first, so that a long list of records never cuts it off.
        sources = sorted(state.get("sources", []), key=lambda s: s.kind != COLLEAGUE)
        yield Answer(
            text=state["text"],
            tools_used=list(dict.fromkeys(state["tools_used"])),
            warnings=list(dict.fromkeys(state["warnings"])),
            learned=state.get("learned", []),
            playbook=state["playbook"].title if state.get("playbook") else "",
            actions=state.get("suggested", []),
            jobs=state.get("jobs", []),
            sources=list(dict.fromkeys(sources))[:MAX_SOURCES],
            failed=list(dict.fromkeys(state.get("failed", []))),
            changes=state.get("held", []),
            evidence=state.get("evidence", []),
            unproven=list(dict.fromkeys(state.get("unproven", []))),
            asks=bool(state.get("unclear")),
        )

    async def _controlled(self, can_act: bool, own_chat: bool) -> AgentState:
        """What the user's rules leave of it. If they cannot be read, only reading."""
        try:
            rules = rules_from(await self._rules.chosen())
        except DomainError as error:
            warning = (
                "Couldn't load your permissions, so Autobot can only view information for now. "
                f"{error}"
            )
            return {"can_act": False, "warnings": [warning] if own_chat else []}
        can_act = can_act and rules["erp"]["final"] != Sharing.OFF
        # A scheduled run only reads, and may prepare approvals.
        return {"rules": rules, "can_act": can_act} if own_chat else {"can_act": can_act}

    async def _parts(self, state: AgentState) -> AsyncGenerator[tuple[str, Any], None]:
        """Runs the graph: "custom" parts are events from nodes, "values" the state after a step.

        It runs in a task of its own, cancelled when this generator ends. The web server stops a
        request through a cancel scope, which LangGraph does not pass on to its running nodes:
        they would carry on, and cost money, with nobody waiting for the answer.
        """
        queue: asyncio.Queue[tuple[str, Any] | None] = asyncio.Queue()

        async def run() -> None:
            try:
                async for part in self._graph.astream(
                    state, {"callbacks": [CALLS]}, stream_mode=["custom", "values"]
                ):
                    queue.put_nowait(part)
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(run())
        self._runs.add(task)  # the event loop alone would not keep it alive
        task.add_done_callback(self._runs.discard)
        try:
            while (part := await queue.get()) is not None:
                yield part
            await task  # raises what went wrong, if anything
        finally:
            task.cancel()
