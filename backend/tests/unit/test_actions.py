"""A record changes only if the user confirmed it and it is still what they saw."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace

import pytest
from langchain_core.tools import StructuredTool

from assistant.application.use_cases.decide_actions import DecideActions
from assistant.domain.entities.action import Action
from assistant.domain.errors import DomainError
from assistant.infrastructure.agent.suggest import suggestion_tool
from assistant.infrastructure.sources.erp_actions import ErpActionRunner
from tests.unit.test_app import TUNNEL, FakeAgent, client

STEPS = {"Pending Review": {"Completed": "Completed", "Reject": "Rejected"}}


class FakeErp:
    """Tasks that wait for review, behind the real tools' names and reply shapes."""

    def __init__(self, *names, reply="normal"):
        self.states = dict.fromkeys(names, "Pending Review")
        self.modified = dict.fromkeys(names, "2026-12-05 10:00:00")
        self.calls = []
        self.reply = reply
        self.offline = False

    def get_list(self, doctype, filters, fields, limit):
        name = filters[0][2]
        if name not in self.states:
            return []
        return [
            {
                "name": name,
                "subject": f"Work {name}",
                "employee_name": "Ravi",
                "current_date": "2026-12-05",
                "modified": self.modified[name],
            }
        ]

    def get_workflow_actions(self, doctype, name):
        state = self.states.get(name, "")
        steps = STEPS.get(state, {})
        return {
            "current_state": state,
            "actions": [{"action": a, "next_state": s} for a, s in steps.items()],
        }

    def apply_workflow(self, doctype, name, action, expected_state):
        self.calls.append((name, action, expected_state))
        if self.reply == "refuses":
            raise PermissionError("You may not approve this.")
        if self.reply != "lost before":
            self.states[name] = STEPS[expected_state][action]
        if self.reply.startswith("lost"):
            raise ConnectionError("connection lost")

    def tools(self, names):
        def make(name):
            async def call(**kwargs):
                try:
                    data = getattr(self, name)(**kwargs)
                except PermissionError as error:
                    return json.dumps({"code": "permission_denied", "message": str(error)})
                return json.dumps({"status": "success", "data": data})

            schema = {"type": "object", "properties": {}, "additionalProperties": True}
            return StructuredTool(name=name, description=name, args_schema=schema, coroutine=call)

        return [make(name) for name in sorted(names)]

    @asynccontextmanager
    async def tools_for_actions(self, server, names):
        if self.offline:
            raise ConnectionError("offline")
        yield self.tools(names)


class FakeStore:
    configured = True

    def __init__(self):
        self.kept = {}
        self.cannot_log = False

    async def add(self, actions):
        added = [
            replace(a, id=f"00000000-0000-4000-8000-{len(self.kept) + i:012}")
            for i, a in enumerate(actions)
        ]
        self.kept |= {a.id: a for a in added}
        return added

    async def recent(self):
        return list(self.kept.values())

    async def get(self, ids):
        return [self.kept[i] for i in ids if i in self.kept]

    async def claim(self, ids):
        claimed = [a for a in await self.get(ids) if a.status == "waiting"]
        self.kept |= {a.id: replace(a, status="running") for a in claimed}
        return claimed

    async def finish(self, action_id, outcome):
        if self.cannot_log:
            raise DomainError("No database.")
        self.kept[action_id] = replace(
            self.kept[action_id], status=outcome.status, result=outcome.result
        )

    async def dismiss(self, ids):
        self.kept |= {
            a.id: replace(a, status="dismissed")
            for a in await self.get(ids)
            if a.status == "waiting"
        }

    def _after(self, ids, *was, **values):
        self.kept |= {i: replace(self.kept[i], **values) for i in ids if self.kept[i].status in was}

    async def settle(self, ids, result):
        self._after(ids, "unknown", status="done", result=result)

    async def reopen(self, ids):
        self._after(ids, "unknown", "failed", status="waiting", result="")


def task(name, **changes):
    values = {
        "doctype": "Task",
        "record": name,
        "decision": "approve",
        "title": f"Work {name}",
        "person": "Ravi",
        "from_state": "Pending Review",
        "to_state": "Completed",
        "modified": "2026-12-05 10:00:00",
        "reason": "Looks complete.",
    }
    return Action(**{**values, **changes})


def confirm(erp, *actions, store=None):
    store = store or FakeStore()

    async def run():
        added = await store.add(list(actions))
        return await DecideActions(store, ErpActionRunner(erp)).confirm([a.id for a in added])

    return asyncio.run(run())


def test_confirmed_actions_are_carried_out_and_read_back():
    erp = FakeErp("T-1", "T-2")
    done = confirm(erp, task("T-1"), task("T-2", decision="reject", to_state="Rejected"))
    assert [a.status for a in done] == ["done", "done"]
    assert erp.calls == [
        ("T-1", "Completed", "Pending Review"),
        ("T-2", "Reject", "Pending Review"),
    ]


@pytest.mark.parametrize(
    ("action", "says"),
    [
        (task("T-1", modified="2026-12-04 08:00:00"), "changed after it was checked"),
        (task("T-1", from_state="Draft"), "already Pending Review"),
        (task("T-9"), "Failed: "),
        (task("T-1", doctype="Expense Claim"), "not something I may do"),
        (task("T-1", decision="delete"), "not something I may do"),
        (task("T-1", to_state="Paid"), "no longer available"),
    ],
)
def test_anything_that_is_not_as_confirmed_is_left_alone(action, says):
    erp = FakeErp("T-1")
    (result,) = confirm(erp, action)
    assert (result.status, says in result.result) == ("failed", True), result
    assert erp.calls == []


@pytest.mark.parametrize(
    ("reply", "status"),
    [("refuses", "failed"), ("lost after", "done"), ("lost before", "unknown")],
)
def test_the_record_decides_what_happened_and_nothing_is_tried_twice(reply, status):
    erp = FakeErp("T-1", reply=reply)
    (result,) = confirm(erp, task("T-1"))
    assert result.status == status
    assert len(erp.calls) == 1


def test_one_failure_does_not_stop_the_others():
    erp = FakeErp("T-2")
    assert [a.status for a in confirm(erp, task("T-1"), task("T-2"))] == ["failed", "done"]


def test_without_a_connection_nothing_is_done():
    erp = FakeErp("T-1", "T-2")
    erp.offline = True
    assert [a.status for a in confirm(erp, task("T-1"), task("T-2"))] == ["failed", "failed"]


def test_confirming_twice_does_it_once():
    erp, store = FakeErp("T-1"), FakeStore()
    decide = DecideActions(store, ErpActionRunner(erp))

    async def run():
        (action,) = await store.add([task("T-1")])
        await asyncio.gather(decide.confirm([action.id]), decide.confirm([action.id]))
        return await decide.confirm([action.id])

    assert [a.status for a in asyncio.run(run())] == ["done"]
    assert len(erp.calls) == 1


def test_a_change_that_cannot_be_logged_is_still_reported():
    store = FakeStore()
    store.cannot_log = True
    (result,) = confirm(FakeErp("T-1"), task("T-1"), store=store)
    assert (result.status, "log" in result.result) == ("done", True)


# What the model can do


def suggest(erp, *calls):
    suggested = []
    tool = suggestion_tool(erp.tools({"get_list", "get_workflow_actions"}), suggested)

    async def run():
        return [await tool.ainvoke({"actions": items}) for items in calls]

    return suggested, asyncio.run(run())


def item(record, **changes):
    values = {"doctype": "Task", "decision": "approve", "reason": "ok", "needs_attention": False}
    return {**values, "record": record, **changes}


def test_a_suggestion_holds_the_erp_facts_and_changes_nothing():
    erp = FakeErp("T-1")
    (action,), (reply,) = suggest(erp, [item("T-1", reason="Says  what\nwas done." + "x" * 999)])
    assert (action.title, action.person) == ("Work T-1 (due 2026-12-05)", "Ravi")
    assert (action.from_state, action.to_state) == ("Pending Review", "Completed")
    assert action.reason.startswith("Says what was done.") and len(action.reason) == 300
    assert "waiting for the user's approval" in reply
    assert (erp.calls, erp.states) == ([], {"T-1": "Pending Review"})


def test_what_the_erp_does_not_offer_is_not_suggested():
    erp = FakeErp("T-1")
    erp.states["T-1"] = "Completed"
    suggested, (reply,) = suggest(erp, [item("T-1"), item("T-9")])
    assert suggested == []
    assert reply.count("not added") == 2


def test_other_record_types_cannot_even_be_named():
    with pytest.raises(ValueError):
        suggest(FakeErp("T-1"), [item("T-1", doctype="Expense Claim")])


def test_a_card_holds_twenty_and_each_record_once():
    names = [f"T-{i}" for i in range(25)]
    suggested, replies = suggest(
        FakeErp(*names), [item(n) for n in names[:15]], [item(n) for n in names]
    )
    assert [a.record for a in suggested] == names[:20]
    assert (replies[1].count("already"), replies[1].count("full")) == (15, 5)


# The web interface

BODY = {"question": "approve it"}


def app(tmp_path, erp, *actions):
    store = FakeStore()
    api = client(tmp_path, FakeAgent(*actions), actions=store, erp=erp)
    return api, store


def test_a_suggestion_is_confirmed_through_the_page(tmp_path):
    erp = FakeErp("T-1", "T-2")
    api, _ = app(tmp_path, erp, task("T-1"), task("T-2"))
    first, second = (a["id"] for a in api.post("/api/ask", json=BODY).json()["actions"])
    assert erp.calls == []
    (done,) = api.post("/api/actions/confirm", json={"ids": [first]}).json()
    assert (done["status"], erp.calls) == ("done", [("T-1", "Completed", "Pending Review")])
    (dismissed,) = api.post("/api/actions/dismiss", json={"ids": [second]}).json()
    (still,) = api.post("/api/actions/confirm", json={"ids": [second]}).json()
    assert (dismissed["status"], still["status"]) == ("dismissed", "dismissed")
    assert len(api.get("/api/actions").json()["items"]) == 2
    assert [a["id"] for a in api.get(f"/api/actions?ids={second}").json()["items"]] == [second]
    assert len(erp.calls) == 1


@pytest.mark.parametrize("headers", [TUNNEL, {"origin": "https://evil.example"}])
def test_nobody_else_can_be_offered_or_confirm_anything(tmp_path, headers):
    erp = FakeErp("T-1")
    api, store = app(tmp_path, erp, task("T-1"))
    (action,) = api.post("/api/ask", json=BODY).json()["actions"]
    ids = {"ids": [action["id"]]}
    assert api.post("/api/actions/confirm", json=ids, headers=headers).status_code == 403
    assert api.post("/api/actions/dismiss", json=ids, headers=headers).status_code == 403
    for path in ("settle", "reopen"):
        assert api.post(f"/api/actions/{path}", json=ids, headers=headers).status_code == 403
    assert api.get("/api/actions", headers=headers).status_code == 403
    api.post("/api/ask", json=BODY, headers=headers)
    assert api.agent.can_act is False
    assert (erp.calls, store.kept[action["id"]].status) == ([], "waiting")


def test_too_many_at_once_are_refused(tmp_path):
    api, _ = app(tmp_path, FakeErp())
    ids = [f"00000000-0000-4000-8000-{i:012}" for i in range(21)]
    assert api.post("/api/actions/confirm", json={"ids": ids}).status_code == 422
