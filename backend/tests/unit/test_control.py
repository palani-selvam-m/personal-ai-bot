"""A bot changes only what its owner lets it. No AI, Teams or ERP takes part: all are stand-ins."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool, ToolException

import assistant
from assistant.application.use_cases.ask_agent import AskAgent
from assistant.application.use_cases.decide_changes import DecideChanges
from assistant.config import Settings
from assistant.domain.entities.identity import LOCAL_USER
from assistant.domain.entities.memory import Memory
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import Sharing
from assistant.domain.policies.control import (
    CONTROLLED,
    OURS,
    Kind,
    Who,
    decide_use,
    kind_of_use,
    level_from,
    parsed,
    rules_from,
)
from assistant.domain.policies.team_chart import Place
from assistant.infrastructure.agent.answer_for_others import AgreedSources
from assistant.infrastructure.agent.gate import Gate
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.nodes import specialist, supervise, write
from assistant.infrastructure.agent.nodes.supervise import Plan
from assistant.infrastructure.sources import teams_messages
from assistant.infrastructure.sources.changes import ChangeRunner
from assistant.infrastructure.sources.mcp import McpSources
from evals.sources import FakeMemory
from tests.unit.company import ID, PALANI, Org
from tests.unit.test_actions import FakeStore
from tests.unit.test_agent_graph import FakeGmail, FakeJev, FakeSpecialistModel, FakeSupervisor
from tests.unit.test_agent_graph import FakeWriter as Writer
from tests.unit.test_app import TUNNEL, client

READS, WRITES = {"readOnlyHint": True}, {"readOnlyHint": False, "destructiveHint": False}
DESTROYS = {"readOnlyHint": False, "destructiveHint": True}
CHANGE, FINAL = ("teams", "change"), ("teams", "final")
START = rules_from({})


# The rules


def test_every_combination_of_who_kind_and_choice():
    choices = ["allow", "ask", "off", "nonsense", ""]
    for who, connector, kind, choice, playbook in product(
        Who, (*CONTROLLED, "outlook"), Kind, choices, (False, True)
    ):
        rules = rules_from({(connector, str(kind)): choice})
        use = decide_use(who, connector, kind, rules, playbook)
        if kind is Kind.READ:
            wanted = Sharing.ALLOW
        elif who is not Who.OWNER or connector == "outlook" or choice in ("off", "nonsense", ""):
            wanted = Sharing.OFF
        else:
            wanted = Sharing.ASK if playbook or kind is Kind.FINAL else Sharing(choice)
        assert use is wanted, (who, connector, kind, choice, playbook)


def test_it_starts_with_changes_at_once_and_final_steps_after_a_click():
    assert START == {c: {"change": "allow", "final": "ask"} for c in CONTROLLED}
    assert decide_use(Who.OWNER, "teams", Kind.CHANGE, {}) is Sharing.OFF  # nothing known, no


@pytest.mark.parametrize(
    ("change", "final", "level"),
    [
        ("allow", "ask", "some"),
        ("ask", "ask", "ask"),
        ("off", "off", "look"),
        # Chosen while each could be set by itself: the stricter level.
        ("allow", "allow", "some"),
        ("ask", "allow", "ask"),
        ("allow", "off", "look"),
        ("off", "allow", "look"),
        ("nonsense", "ask", "look"),
    ],
)
def test_a_mix_of_choices_counts_as_the_stricter_level(change, final, level):
    assert level_from({CHANGE: change, FINAL: final}, "teams") == level
    assert level_from({CHANGE: change, FINAL: final}, "erp") == "some"


@pytest.mark.parametrize(
    ("tool", "hints", "args", "kind"),
    [
        ("teams_get_messages", READS, {}, "read"),
        ("teams_status", {}, {}, "read"),
        ("gmail_search", None, {}, "read"),
        ("gmail_draft", None, {}, "change"),
        ("gmail_organize", None, {}, "change"),
        ("gmail_send", None, {}, "final"),
        ("gmail_reply", None, {}, "final"),
        ("gmail_trash", None, {}, "final"),
        ("teams_query", READS, {"action": "help"}, "read"),
        ("teams_send_message", WRITES, {}, "change"),
        ("teams_remove_reaction", WRITES, {}, "change"),
        ("teams_delete_message", WRITES, {}, "final"),  # whatever the server says
        ("teams_leave_group", READS, {}, "final"),
        ("teams_logout", {}, {}, "final"),
        ("teams_do", DESTROYS, {}, "final"),
        ("teams_do", DESTROYS, {"action": "help"}, "read"),
        ("teams_do", DESTROYS, {"action": "send_message", "args": {}}, "change"),
        ("teams_do", DESTROYS, {"action": "teams_delete_message"}, "final"),
        ("teams_do", DESTROYS, {"action": "pin_message"}, "final"),
        ("teams_do", DESTROYS, {"action": "get_messages"}, "final"),
        ("apply_workflow", WRITES, {}, "final"),
        ("submit_doc", WRITES, {}, "change"),
        ("something_new", {}, {}, "final"),
        ("something_new", None, None, "final"),
        ("something_new", {"readOnlyHint": False}, {}, "final"),
        ("get_list", READS, {"filters": {"status": "Open"}}, "read"),
        ("update_doc", WRITES, {"values": {"current_date": "2027-01-04"}}, "change"),
        ("update_doc", WRITES, {"values": {"status": "Completed"}}, "final"),
        ("update_doc", WRITES, {"values": '{"workflow_state": "Completed"}'}, "final"),
        ("update_doc", WRITES, {"fieldname": "status", "value": "Completed"}, "final"),
        ("update_doc", WRITES, {"values": [{"rows": [{"docstatus": 1}]}]}, "final"),
        ("create_doc", WRITES, {"values": {"status": "Open", "docstatus": 0}}, "change"),
        ("create_doc", WRITES, {"values": {"status": "Approved"}}, "final"),
        ("create_doc", {}, {"values": {"subject": "status"}}, "change"),
    ],
)
def test_the_kind_of_every_use(tool, hints, args, kind):
    assert kind_of_use(tool, hints, args) == kind


def test_our_list_knows_every_changing_tool_of_the_teams_connector():
    source = Path(assistant.__file__).parents[4] / "msteams-personal-mcp/src/core/tools.js"
    if not source.is_file():
        pytest.skip("The connector is not next to this repository.")
    listed = source.read_text("utf-8").split("TOOL_KINDS = {")[1].split("};")[0]
    parts = [part.strip() for part in listed.split(",") if ":" in part]
    kinds = dict(part.split(": ") for part in parts)
    for tool, kind in kinds.items():
        kind = kind.strip("'")
        if kind in ("write", "destructive"):
            assert OURS[tool] == ("change" if kind == "write" else "final"), tool
        else:
            assert tool not in OURS


# Teams and the ERP, in memory


class World:
    """Both servers. `done` is all that was really changed, in order."""

    configured = ["erp", "teams"]

    def __init__(self):
        self.done = []
        self.modified = {"TASK-1": "10:00", "TASK-2": "10:00"}
        self.values = {}  # what was written into which record
        self.forgets = self.hides = False  # says yes and changes nothing; cannot be read after it
        self.fails = None
        self.offline = False

    def _teams(self, name, args):
        if name == "teams_get_group_info":
            if args["conversationId"] != "19:team":
                raise ToolException("No such chat.")
            return {"topic": "Release", "members": [
                {"name": "You", "mri": "me", "isMe": True}, {"name": "Asha", "mri": "8:asha"},
            ]}  # fmt: skip
        if name == "teams_get_message":
            return {"from": "Asha", "text": "Old plan"}
        return self._changed(name, args) or {"sent": True}

    def _erp(self, name, args):
        if name == "get_list":
            record = args["filters"][0][2]
            if self.hides and self.done:
                raise ConnectionError("away")
            if record not in self.modified:
                return []
            if "odd_field" in args["fields"]:
                raise PermissionError("Field not permitted")
            row = {"name": record, "modified": self.modified[record], "subject": "Login page",
                   "employee_name": "Ravi", "current_date": "2027-01-01",
                   "status": "Open", **self.values.get(record, {})}  # fmt: skip
            return [{f: row[f] for f in args["fields"] if f in row}]
        if name in self.modified or (record := args.get("name")) in self.modified:
            self.modified[record] += "+"
        self._changed(name, args)
        record = args.get("name") or "TASK-9"
        self.modified.setdefault(record, "10:00")
        if not self.forgets and name != "apply_workflow":
            self.values.setdefault(record, {}).update(parsed(args.get("values", {})))
        return {"name": record}

    def _changed(self, name, args):
        if self.fails:
            raise self.fails
        self.done.append((name, args))

    def tools(self, server):
        def make(name, hints):
            async def run(**args):
                if server == "teams":
                    return json.dumps(self._teams(name, args)), None
                try:
                    data = self._erp(name, args)
                except PermissionError as error:
                    return json.dumps({"status": "error", "message": str(error)}), None
                return json.dumps({"status": "success", "data": data}), None

            return StructuredTool(
                name=name, description=name, coroutine=run, metadata=hints,
                args_schema={"type": "object", "properties": {}, "additionalProperties": True},
                response_format="content_and_artifact", handle_tool_error=True,
            )  # fmt: skip

        if server == "teams":
            kinds = {
                "teams_get_group_info": READS, "teams_get_message": READS,
                "teams_send_message": WRITES, "teams_delete_message": DESTROYS,
                "teams_create_group_chat": WRITES, "teams_do": DESTROYS, "teams_login": {},
            }  # fmt: skip
        else:
            kinds = {"get_list": READS, "get_current_user": READS, "update_doc": WRITES,
                     "create_doc": WRITES, "apply_workflow": WRITES}  # fmt: skip
        return [make(name, hints) for name, hints in kinds.items()]

    @asynccontextmanager
    async def tools_for_actions(self, server, names):
        if self.offline:
            raise ConnectionError("offline")
        yield [t for t in self.tools(server) if t.name in names]


class Mcp(McpSources):
    """The real choice of tools, in front of that world."""

    configured = ["erp", "teams"]
    erp_url = ""

    def __init__(self, world):
        self.world = world

    @asynccontextmanager
    async def _open(self, server, wanted):
        yield [t for t in self.world.tools(server) if wanted(t)]


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(teams_messages, "PAUSE", 0)
    return World()


def use(gate, world, tool, server="teams", **args):
    tools = {t.name: t for t in gate.guard(server, world.tools(server))}
    call = {"type": "tool_call", "id": "1", "name": tool, "args": args}
    return asyncio.run(tools[tool].ainvoke(call)).text


SEND = {"conversationId": "19:team", "text": "Hi all"}
DELETE = {"conversationId": "19:team", "messageId": "7"}


def test_a_change_is_made_at_once_and_a_final_step_waits(world):
    gate = Gate(START)
    assert "sent" in use(gate, world, "teams_send_message", **SEND)
    assert world.done == [("teams_send_message", SEND)] and gate.held == []
    reply = use(gate, world, "teams_delete_message", **DELETE)
    assert "Not done yet" in reply and "Release" in reply
    (held,) = gate.held
    assert (held.tool, held.args, held.kind) == ("teams_delete_message", DELETE, "final")
    assert held.title == "Delete your message" and held.place == "Release (2 people: Asha)"
    assert held.details == [["The message", "Asha: Old plan"]]
    assert len(world.done) == 1


def test_asking_twice_makes_one_card_entry(world):
    gate = Gate(START)
    use(gate, world, "teams_delete_message", **DELETE)
    use(gate, world, "teams_do", action="delete_message", args=DELETE)  # the same, another way
    assert len(gate.held) == 1 and world.done == []


@pytest.mark.parametrize("choice", ["off", "nonsense"])
def test_what_is_switched_off_is_refused_and_not_put_on_a_card(world, choice):
    gate = Gate(rules_from({CHANGE: choice, FINAL: choice}))
    for tool, args in (
        ("teams_send_message", SEND),
        ("teams_delete_message", DELETE),
        ("teams_do", {"action": "send_message", "args": SEND}),
        ("teams_do", {"action": "brand_new"}),
    ):
        assert "switched this off" in use(gate, world, tool, **args)
    assert (gate.held, world.done) == ([], [])


def test_everything_a_playbook_leads_to_waits(world):
    gate = Gate(rules_from({FINAL: "allow"}), by_playbook=True)
    use(gate, world, "teams_send_message", **SEND)
    use(gate, world, "teams_delete_message", **DELETE)
    use(gate, world, "update_doc", "erp", doctype="Task", name="TASK-1",
        values={"current_date": "2027-01-04"})  # fmt: skip
    assert len(gate.held) == 3 and world.done == []
    assert (gate.held[0].text, gate.held[0].args) == ("Hi all", {"conversationId": "19:team"})
    assert gate.held[2].place == "Task TASK-1: Login page, Ravi"
    assert gate.held[2].details == [["Current date", "2027-01-04 (now 2027-01-01)"]]


def test_a_task_cannot_be_closed_as_a_plain_change(world):
    gate = Gate(START)
    for values in ({"status": "Completed"}, '{"status": "Completed"}'):
        use(gate, world, "update_doc", "erp", doctype="Task", name="TASK-1", values=values)
    assert world.done == [] and {c.kind for c in gate.held} == {"final"}
    assert gate.held[0].details == [["Status", "Completed (now Open)"]]


def test_the_card_says_when_code_could_not_look_it_up(world):
    gate = Gate(START, by_playbook=True)
    reply = use(gate, world, "teams_send_message", conversationId="19:other", text="Hi")
    assert "could not be looked up" in reply
    use(gate, world, "teams_create_group_chat", members=["8:who"], topic="New")
    use(gate, world, "update_doc", "erp", doctype="Task", name="TASK-1", odd_field="x")
    assert [c.checked for c in gate.held] == [False, False, True]
    assert gate.held[0].place == "19:other"


def test_a_record_that_does_not_exist_gets_no_card(world):
    gate = Gate(START)
    args = {"doctype": "Task", "name": "TASK-X", "action": "Reject"}
    reply = use(gate, world, "apply_workflow", "erp", **args)
    assert "was not found" in reply and gate.held == []


def test_a_sign_in_cannot_be_begun_from_the_chat(world):
    names = {t.name for t in Gate(START).guard("teams", world.tools("teams"))}
    assert "teams_login" not in names and "teams_do" in names


def test_every_tool_is_only_opened_in_front_of_the_gate():
    code = Path(assistant.__file__).parent
    users = {f.name for f in code.rglob("*.py") if ".every_tool(" in f.read_text("utf-8")}
    assert users == {"specialist.py"}


def test_a_colleague_gets_only_what_reads(world):
    async def names(source):
        async with AgreedSources(Mcp(world), {"erp", "teams"}).tools(source) as tools:
            return {t.name for t in tools}

    assert asyncio.run(names("teams")) == {"teams_get_group_info", "teams_get_message"}
    assert asyncio.run(names("erp")) == {"get_list", "get_current_user"}


# In the chat


class Rules:
    configured = True

    def __init__(self, fails=False, **chosen):
        self._chosen = {tuple(k.split("_")): v for k, v in chosen.items()}
        self._fails = fails

    async def chosen(self):
        if self._fails:
            raise DomainError("The database is down.")
        return self._chosen

    async def choose(self, connector, choices):
        self._chosen |= {(connector, kind): choice for kind, choice in choices.items()}


class Calling(FakeSpecialistModel):
    """Calls these tools if it has them, then says what it was told."""

    script: SimpleNamespace  # `calls` to make, and `told`: the tools each specialist had

    def bind_tools(self, tools, **kwargs):
        names = {t.name for t in tools}
        # The tools are bound again before every step: the calls are made in the first.
        first_step = not self.script.told
        wanted = [c for c in self.script.calls if c["name"] in names and first_step]
        self.script.told.append(names)
        first = AIMessage("", tool_calls=[{**c, "id": str(i)} for i, c in enumerate(wanted)])
        said = [first] if wanted else []
        return Calling(
            messages=iter([*said, AIMessage("Reported.")]), disable_streaming=True,
            script=self.script,
        )  # fmt: skip


@pytest.fixture
def chat(monkeypatch, world):
    def ask(rules, *calls, name="communication", own=True, playbook=False, change=True, **planned):
        plan = Plan(
            assignments=[{"specialist": name, "task": "do it"}], needs_followup=False,
            playbook="1" if playbook else "", change_now=change, **planned,
        )  # fmt: skip
        ask.supervisor, ask.writer, ask.told = FakeSupervisor(plan), Writer(), []
        calls = [{"name": tool, "args": args} for tool, args in calls]
        model = Calling(messages=iter([]), script=SimpleNamespace(calls=calls, told=ask.told))
        monkeypatch.setattr(supervise, "chat_model", lambda _: ask.supervisor)
        monkeypatch.setattr(write, "chat_model", lambda _: ask.writer)
        monkeypatch.setattr(specialist, "chat_model", lambda _: model)
        steps = Memory("playbook", "1. Delete it.", "Cleaning", "cleaning up", id="p")
        memory = FakeMemory([steps] if playbook else [])
        agent = LangGraphAgent(
            Settings(_env_file=None, openai_api_key="test"), FakeGmail(), Mcp(world), FakeJev(),
            memory, user_id=FakeMemory.USER, rules=rules,
        )  # fmt: skip
        return asyncio.run(agent.ask("Do it", [], can_act=True, can_follow_up=own))

    return ask


def test_in_the_own_chat_the_rules_decide(chat, world):
    sending, deleting = ("teams_send_message", SEND), ("teams_delete_message", DELETE)
    answer = chat(Rules(), sending, deleting)
    assert [c.tool for c in answer.changes] == ["teams_delete_message"]
    assert world.done == [("teams_send_message", SEND)]
    answer = chat(Rules(teams_change="ask"), sending, deleting)
    assert [c.tool for c in answer.changes] == ["teams_send_message", "teams_delete_message"]
    answer = chat(Rules(teams_change="off"), sending, deleting)
    assert answer.changes == [] and len(world.done) == 1


def test_a_question_cannot_change_anything_whatever_the_model_tries(chat, world):
    calls = [("teams_send_message", SEND), ("teams_do", {"action": "help"})]
    answer = chat(Rules(teams_change="allow", teams_final="allow"), *calls, change=False)
    assert (answer.changes, world.done) == ([], [])
    assert not {"teams_send_message", "teams_do", "teams_delete_message"} & chat.told[0]


def test_a_playbook_gives_no_rights(chat, world):
    calls = [("teams_send_message", SEND), ("teams_delete_message", DELETE)]
    answer = chat(Rules(teams_final="allow"), *calls, playbook=True)
    assert answer.playbook == "Cleaning"
    assert len(answer.changes) == 2 and world.done == []


@pytest.mark.parametrize(
    ("rules", "own"), [(Rules(), False), (Rules(fails=True), True), (None, True)]
)
def test_a_check_and_unreadable_rules_leave_only_reading(chat, world, rules, own):
    answer = chat(rules, ("teams_send_message", SEND), ("teams_do", {"action": "help"}), own=own)
    assert (answer.changes, world.done) == ([], [])
    assert not {"teams_send_message", "teams_do", "teams_delete_message"} & chat.told[0]
    told = any("only view information" in w for w in answer.warnings)
    assert told is bool(rules and rules._fails)


@pytest.mark.parametrize(
    ("final", "own", "card"),
    [("ask", True, True), ("allow", True, True), ("off", True, False),
     ("ask", False, True), ("allow", False, True), ("off", False, False)],
)  # fmt: skip
def test_approvals_keep_their_card_unless_the_rules_say_otherwise(chat, final, own, card):
    chat(Rules(erp_final=final), name="task", own=own, wants_action=True)
    assert ("suggest_actions" in chat.told[0]) is card


def test_the_models_are_told_what_they_can_do(chat):
    chat(Rules())
    supervisor = chat.supervisor.sent[0][0]["content"]
    assert "Set change_now to true" in supervisor and "not change_now" in supervisor
    chat(Rules(), own=False)
    assert "change_now" not in chat.supervisor.sent[0][0]["content"]


# After the click


class Store(FakeStore):
    async def reword(self, change_id, text):
        change = self.kept[change_id]
        if change.status == "waiting" and change.text:
            self.kept[change_id] = replace(change, text=text)


def hold(world, *calls):
    gate = Gate(START, by_playbook=True)
    for server, tool, args in calls:
        use(gate, world, tool, server, **args)
    store = Store()
    kept = asyncio.run(store.add(gate.held))
    return DecideChanges(store, ChangeRunner(world)), [c.id for c in kept], store


def test_exactly_what_was_shown_is_done_once(world):
    decide, ids, _ = hold(world, ("teams", "teams_send_message", SEND),
                          ("teams", "teams_delete_message", DELETE))  # fmt: skip
    (sent,) = asyncio.run(decide.confirm(ids[:1]))
    assert (sent.status, world.done) == ("done", [("teams_send_message", SEND)])
    asyncio.run(decide.confirm(ids[:1]))
    asyncio.run(decide.dismiss(ids[1:]))
    asyncio.run(decide.confirm(ids[1:]))
    assert len(world.done) == 1


def test_the_owner_can_change_the_text_and_nothing_else(world):
    decide, ids, store = hold(world, ("teams", "teams_send_message", SEND),
                              ("teams", "teams_delete_message", DELETE))  # fmt: skip
    for bad in ("  ", "x" * 5000):
        with pytest.raises(DomainError):
            asyncio.run(decide.confirm(ids[:1], {ids[0]: bad}))
    asyncio.run(decide.confirm(ids, {ids[0]: "Hello", ids[1]: "Hello", "other": "x"}))
    assert world.done == [
        ("teams_send_message", {**SEND, "text": "Hello"}), ("teams_delete_message", DELETE),
    ]  # fmt: skip


def test_a_failure_is_told_as_what_it_is(world):
    for problem, status in (
        (ToolException("Sending failed (403)"), "failed"),
        (ToolException("The connection broke"), "unknown"),
        (TimeoutError(), "unknown"),
    ):
        decide, ids, _ = hold(world, ("teams", "teams_send_message", SEND))
        world.fails = problem
        assert asyncio.run(decide.confirm(ids))[0].status == status
        world.fails = None
    decide, ids, _ = hold(world, ("teams", "teams_send_message", SEND))
    world.offline = True
    assert asyncio.run(decide.confirm(ids))[0].status == "failed"
    assert world.done == []


def unclear(world):
    decide, ids, store = hold(world, ("teams", "teams_send_message", SEND))
    world.fails = TimeoutError()
    asyncio.run(decide.confirm(ids))
    world.fails = None
    return decide, ids, store


def test_what_was_unclear_is_closed_once_the_owner_looked(world):
    decide, ids, _ = unclear(world)
    (change,) = asyncio.run(decide.settle(ids))
    assert (change.status, change.result) == ("done", "Marked as done by you.")
    assert asyncio.run(decide.reopen(ids))[0].status == "done"  # nothing is unclear any more
    asyncio.run(decide.confirm(ids))
    assert world.done == []


def test_sending_it_again_needs_one_more_click(world):
    decide, ids, _ = unclear(world)
    (change,) = asyncio.run(decide.reopen(ids))
    assert (change.status, change.result, world.done) == ("waiting", "", [])
    assert asyncio.run(decide.settle(ids))[0].status == "waiting"  # only what is unclear
    asyncio.run(decide.confirm(ids))
    asyncio.run(decide.reopen(ids))
    asyncio.run(decide.confirm(ids))
    assert world.done == [("teams_send_message", SEND)]


def test_what_failed_can_be_tried_again_but_never_called_done(world):
    decide, ids, _ = hold(world, ("teams", "teams_send_message", SEND))
    world.fails = ToolException("Sending failed (403)")
    asyncio.run(decide.confirm(ids))
    world.fails = None
    assert asyncio.run(decide.settle(ids))[0].status == "failed"
    asyncio.run(decide.reopen(ids))
    assert asyncio.run(decide.confirm(ids))[0].status == "done"


def update(task, **values):
    return "erp", "update_doc", {"doctype": "Task", "name": task, "values": values}


def test_a_record_that_changed_since_is_left_alone(world):
    both = update("TASK-1", priority="High"), update("TASK-2", priority="Low")
    decide, ids, _ = hold(world, *both)
    world.modified["TASK-1"] = "11:00"
    first, second = asyncio.run(decide.confirm(ids))
    assert (first.status, second.status) == ("failed", "done")
    assert "changed after" in first.result and len(world.done) == 1


def test_two_changes_of_one_record_on_a_card_both_work(world):
    decide, ids, _ = hold(world, update("TASK-1", priority="High"), update("TASK-1", odd_field="x"))
    assert [c.status for c in asyncio.run(decide.confirm(ids))] == ["done", "done"]


def test_a_new_record_is_named_and_a_refusal_is_no_change(world):
    new = ("erp", "create_doc", {"doctype": "Task", "values": {"subject": "Test"}})
    decide, ids, _ = hold(world, new)
    assert asyncio.run(decide.confirm(ids))[0].result == (
        "Done in the ERP: TASK-9. Verified: the change was applied."
    )
    decide, ids, _ = hold(world, new)
    world.fails = PermissionError("You may not.")
    (refused,) = asyncio.run(decide.confirm(ids))
    assert (refused.status, refused.result) == ("failed", "Rejected by the ERP: You may not.")


LATER = ("erp", "update_doc", {"doctype": "Task", "name": "TASK-1",
                               "values": {"current_date": "2027-01-09"}})  # fmt: skip


def test_a_yes_of_the_erp_is_no_proof_so_the_record_is_read_again(world):
    decide, ids, _ = hold(world, LATER)
    (done,) = asyncio.run(decide.confirm(ids))
    assert (done.status, done.result.split(". ")[1]) == (
        "done", "Verified: the change was applied."
    )  # fmt: skip
    world.forgets, world.values = True, {}
    decide, ids, _ = hold(world, LATER)
    (other,) = asyncio.run(decide.confirm(ids))
    assert other.status == "unknown"
    assert "Current date shows 2027-01-01 instead of 2027-01-09" in other.result


def test_what_cannot_be_read_back_is_not_called_done(world):
    decide, ids, _ = hold(world, LATER)
    world.hides = True
    (change,) = asyncio.run(decide.confirm(ids))
    assert change.status == "unknown" and "couldn't be verified" in change.result
    assert len(world.done) == 1  # and it is not tried again


def test_a_field_the_erp_does_not_show_is_named(world):
    decide, ids, _ = hold(world, ("erp", "update_doc", {
        "doctype": "Task", "name": "TASK-1", "values": {"odd_field": "x", "subject": "New"},
    }))  # fmt: skip
    (change,) = asyncio.run(decide.confirm(ids))
    assert change.status == "done" and "Couldn't verify Odd field" in change.result


def test_the_model_learns_what_the_record_shows_after_a_change_at_once(world):
    args = {"doctype": "Task", "name": "TASK-1", "values": {"current_date": "2027-01-09"}}
    reply = use(Gate(START), world, "update_doc", "erp", **args)
    assert "Read back by the app: Verified" in reply
    world.forgets, world.values = True, {}
    reply = use(Gate(START), world, "update_doc", "erp", **args)
    assert "this is not certain" in reply and "never say that it was done" in reply


# On the page


def test_only_the_signed_in_page_sets_rules_and_confirms(tmp_path, world):
    decide, ids, store = hold(world, ("teams", "teams_send_message", SEND))
    api = client(tmp_path)
    container = api.app.state.container
    rules = Rules()
    api.app.state.container = replace(
        container, rules=rules, changes=store, decide_changes=decide
    )
    assert api.get("/api/access").json()["levels"] == dict.fromkeys(CONTROLLED, "some")
    rule = {"connector": "teams", "level": "look"}
    for headers in (TUNNEL, {"origin": "https://evil.example"}):
        assert api.put("/api/access", json=rule, headers=headers).status_code == 403
        for path in ("confirm", "dismiss", "settle", "reopen"):
            sent = api.post(f"/api/changes/{path}", json={"ids": ids}, headers=headers)
            assert sent.status_code == 403
        assert api.get("/api/changes", headers=headers).status_code == 403
    assert api.put("/api/access", json=rule).status_code == 204
    assert api.get("/api/access").json()["levels"]["teams"] == "look"
    assert asyncio.run(rules.chosen()) == {CHANGE: "off", FINAL: "off"}
    for wrong in ({"level": "always"}, {"level": ""}, {"connector": "outlook"}):
        assert api.put("/api/access", json={**rule, **wrong}).status_code == 422

    (item,) = api.get("/api/changes").json()["items"]
    assert item["text"] == "Hi all" and "args" not in item and world.done == []
    body = {"ids": ids, "texts": {ids[0]: "Hello"}}
    (done,) = api.post("/api/changes/confirm", json=body).json()
    assert (done["status"], done["text"]) == ("done", "Hello")
    assert world.done == [("teams_send_message", {**SEND, "text": "Hello"})]


def test_the_page_says_who_may_ask_the_nearest_first(tmp_path):
    api, org = client(tmp_path), Org()
    api.app.state.container = replace(api.app.state.container, rules=Rules(), org=org)
    assert api.get("/api/access").json()["asking"] == []  # not on the chart
    org.now = org.now.placed(Place(LOCAL_USER, "Me", "employee", ID[PALANI]))
    palani, karthik = {"name": "Palani M", "role": "Team Lead"}, {"name": "Karthik V", "role": "PM"}
    assert api.get("/api/access").json()["asking"] == [palani, karthik]
    org.leaves(PALANI)
    assert api.get("/api/access").json()["asking"] == [karthik]


def test_a_change_that_cannot_be_kept_is_said_and_not_made(world):
    gate = Gate(START)
    use(gate, world, "teams_delete_message", **DELETE)

    class Broken:
        async def add(self, changes):
            raise DomainError("No database.")

    class Agent:
        async def ask(self, *args):
            from assistant.domain.entities.answer import Answer

            return Answer("It waits.", changes=gate.held)

    answer = asyncio.run(AskAgent(Agent(), changes=Broken())("Delete it", []))
    assert answer.changes == [] and "Nothing was changed" in answer.warnings[0]
    assert world.done == []
