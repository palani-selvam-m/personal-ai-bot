"""The requests that must always work, from the message to what really happened.

No AI is called: the model's part is written down here, also where it once went wrong. So these
tests say whether the app does the right thing with a good or a bad plan. Whether the model makes
good plans is for the evals, which run only when the developer asks.
"""

import asyncio
from types import SimpleNamespace

import pytest

from assistant.config import Settings
from assistant.domain.entities.answer import Message
from assistant.infrastructure.agent.graph import LangGraphAgent
from assistant.infrastructure.agent.nodes import specialist, supervise, write
from assistant.infrastructure.agent.nodes.supervise import Plan
from assistant.infrastructure.agent.plan_check import NOT_DONE, gap
from evals.sources import FakeMemory
from tests.unit.test_agent_graph import FakeGmail, FakeJev, FakeSupervisor, FakeWriter
from tests.unit.test_control import DELETE, SEND, Calling, Mcp, Rules, World

POST = "Post to the release group in Teams: hi all"
OURS = ("finding", "specialist", "assign")  # words of the app that nobody should read


def planned(*names, followup=False, **values):
    given = [{"specialist": n, "task": "do it"} for n in names]
    return Plan(assignments=given, needs_followup=followup, **values)


class Desk:
    """A user's chat with stand-ins for everything outside. `calls`: what the helpers try."""

    def __init__(self, monkeypatch, *plans, calls=(), rules=None):
        self.world, self.told = World(), []
        self.supervisor, self.writer = FakeSupervisor(*plans), FakeWriter()
        script = SimpleNamespace(
            calls=[{"name": name, "args": args} for name, args in calls], told=self.told
        )
        monkeypatch.setattr(supervise, "chat_model", lambda _: self.supervisor)
        monkeypatch.setattr(write, "chat_model", lambda _: self.writer)
        monkeypatch.setattr(
            specialist, "chat_model", lambda _: Calling(messages=iter([]), script=script)
        )
        self._agent = LangGraphAgent(
            Settings(_env_file=None, openai_api_key="test"), FakeGmail(), Mcp(self.world),
            FakeJev(), FakeMemory([]), user_id=FakeMemory.USER, rules=rules or Rules(),
        )  # fmt: skip

    def ask(self, question=POST, history=(), own=True):
        return asyncio.run(
            self._agent.ask(question, list(history), can_act=own, can_follow_up=own)
        )

    @property
    def rounds(self):
        return len(self.supervisor.sent)


@pytest.mark.parametrize("first", [planned(change_now=True), planned()])
def test_a_message_that_nobody_was_given_to_send_is_still_sent(monkeypatch, first):
    """31 December 2026: nobody got the job, and the user read that no finding covered it."""
    right = planned("communication", change_now=True)
    desk = Desk(monkeypatch, first, right, calls=[("teams_send_message", SEND)])
    answer = desk.ask()
    assert desk.world.done == [("teams_send_message", SEND)]  # once, and exactly that
    assert answer.text == "Reported."
    assert "cannot be used as it is" not in desk.supervisor.sent[0][0]["content"]
    assert "cannot be used as it is" in desk.supervisor.sent[1][0]["content"]
    assert desk.supervisor.sent[0][1:] == desk.supervisor.sent[1][1:]


def test_if_nobody_gets_it_again_the_user_is_told_in_plain_words(monkeypatch):
    desk = Desk(monkeypatch, planned(change_now=True), planned(change_now=True))
    answer = desk.ask()
    assert (answer.text, desk.world.done, desk.rounds) == (NOT_DONE, [], 2)
    assert desk.writer.sent is None  # written by code, so no model can soften it
    assert not any(word in answer.text.lower() for word in OURS)


def test_a_second_plan_that_is_unusable_does_not_hide_the_gap(monkeypatch):
    desk = Desk(monkeypatch, planned(change_now=True), None)
    assert (desk.ask().text, desk.world.done) == (NOT_DONE, [])


def test_a_good_plan_costs_no_second_look(monkeypatch):
    desk = Desk(monkeypatch, planned("communication", change_now=True))
    desk.ask()
    assert desk.rounds == 1


def test_a_greeting_stays_a_greeting(monkeypatch):
    desk = Desk(monkeypatch, planned(), planned())
    answer = desk.ask("Thanks!", [Message("assistant", "Sent.")])
    assert (answer.text, answer.warnings, desk.world.done) == ("Merged.", [], [])


def test_a_second_look_gives_no_rights(monkeypatch):
    """A question that is looked at twice still changes nothing, whatever a helper tries."""
    tries = [("teams_send_message", SEND), ("teams_delete_message", DELETE)]
    desk = Desk(monkeypatch, planned(), planned("communication"), calls=tries)
    answer = desk.ask("What did Asha write?")
    assert (desk.world.done, answer.changes) == ([], [])


def test_who_can_only_read_is_not_asked_twice(monkeypatch):
    desk = Desk(monkeypatch, planned())
    desk.ask("status?", own=False)
    assert desk.rounds == 1


def test_deleting_waits_for_a_click_also_after_a_second_look(monkeypatch):
    plans = planned(change_now=True), planned("communication", change_now=True)
    desk = Desk(monkeypatch, *plans, calls=[("teams_delete_message", DELETE)])
    answer = desk.ask("Delete my last message in the release group")
    assert [c.tool for c in answer.changes] == ["teams_delete_message"]
    assert desk.world.done == []


def test_a_change_after_a_lookup_must_be_given_to_somebody(monkeypatch):
    """First who is meant, then the message: the second step may not be lost."""
    look = planned("communication", followup=True, change_now=True)
    assert gap(look, ["communication"], ["communication"]) is None
    lost = gap(planned(), ["communication"], ["communication"], ["autobot"], True, first=False)
    assert lost.blocks and "communication" in lost.problem
    done = gap(planned(), ["task"], ["communication", "task"], ["communication"], True, False)
    assert done is None


ALL = ["task", "communication"]


@pytest.mark.parametrize(
    ("plan", "blocks"),
    [
        (planned(change_now=True), True),
        (planned("task", change_now=True), None),
        (planned("communication", wants_action=True), True),
        (planned("task", wants_action=True), None),
        (planned("task", follow_up="ask"), True),
        (planned("communication", follow_up="watch"), True),
        (planned(follow_up="schedule", change_now=True), None),  # nothing is done now
        (planned(playbook="1"), True),
        (planned(followup=True), False),
        (planned(), False),
    ],
)
def test_what_counts_as_a_gap(plan, blocks):
    found = gap(plan, ALL, ALL, can_change=True)
    assert (found and found.blocks) is blocks


def test_what_nobody_on_offer_could_do_is_no_gap():
    assert gap(planned(wants_action=True), ["communication"], ["communication"]) is None
    assert gap(planned("autobot", change_now=True), ["autobot"], []) is None


def test_switched_off_changes_do_not_move_to_another_place(monkeypatch):
    """With changes in the ERP off, its helper says so. Nothing is sent in Teams instead."""
    rules = Rules(erp_change="off", erp_final="off")
    desk = Desk(monkeypatch, planned("task", change_now=True), rules=rules)
    desk.ask("Close TASK-1")
    assert desk.rounds == 1
    assert {name for name, _ in desk.world.done} <= {"get_current_user"}  # which only reads


def test_the_writer_keeps_the_apps_own_words_to_itself(monkeypatch):
    desk = Desk(monkeypatch, planned("task", "communication", change_now=True))
    desk.ask()
    assert "Never mention those" in desk.writer.sent[0]["content"]
