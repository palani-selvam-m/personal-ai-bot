"""What an answer says must be in what it was made from. No AI: the doubt call is a stand-in."""

import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from assistant.domain.policies.proof import excerpt, unproven
from assistant.infrastructure.agent import proof

RECORDS = [
    '{"name": "TASK-2027-0012", "subject": "Login page", "employee_name": "Asha Rao",'
    ' "current_date": "2027-02-04", "hours": 7.5, "amount": 125000, "email": "asha@x.com"}'
]
TODAY = date(2027, 1, 20)


@pytest.mark.parametrize("answer", [
    "TASK-2027-0012 is due on 4 February 2027.",
    "Asha Rao has it, due Feb 4th, with 7.5 hours.",
    "It costs ₹1,25,000. Write to asha@x.com.",
    "Today is 20 January 2027, and tomorrow is January 21.",
    "There are 3 tasks, and it may take 2 more.",
    "**Next Steps:** ask Asha.",
    "Nothing is overdue.",
])  # fmt: skip
def test_what_the_records_say_is_no_doubt(answer):
    assert unproven(answer, RECORDS, TODAY) == []


@pytest.mark.parametrize("answer, doubt", [
    ("It is due on 9 February 2027.", "9 February 2027"),
    ("See TASK-2027-0099.", "TASK-2027-0099"),
    ("Write to ravi@x.com.", "ravi@x.com"),
    ("It took 12 hours.", "12 hours"),
    ("It costs ₹90,000.", "90,000"),
    ("Kiran Menon has it.", "Kiran Menon"),
])  # fmt: skip
def test_what_they_do_not_say_is_named(answer, doubt):
    assert unproven(answer, RECORDS, TODAY) == [doubt]


def test_each_record_gets_a_fair_part():
    short, long = excerpt(["a" * 10, "b" * 1000], 200).split("\n\n")
    assert short == "a" * 10 and long == "b" * 190 + " [cut]"


class Judge:
    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    def with_structured_output(self, _):
        return self

    async def ainvoke(self, *_):
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(baseless=self.reply)


@pytest.mark.parametrize("reply, left", [
    ([], []),
    (["TASK-2027-0099"], ["TASK-2027-0099"]),
    (["something it made up"], []),
    (ConnectionError("away"), ["TASK-2027-0099", "12 hours"]),
])  # fmt: skip
def test_a_second_look_only_clears_or_confirms_the_doubts(monkeypatch, reply, left):
    judge = Judge(reply)
    monkeypatch.setattr(proof, "chat_model", lambda _: judge)
    found = asyncio.run(proof.baseless(None, "TASK-2027-0099 took 12 hours.", RECORDS))
    assert (sorted(found), judge.calls) == (sorted(left), 1)


def test_without_a_doubt_no_ai_is_asked(monkeypatch):
    judge = Judge([])
    monkeypatch.setattr(proof, "chat_model", lambda _: judge)
    assert asyncio.run(proof.baseless(None, "TASK-2027-0012 is open.", RECORDS)) == []
    assert judge.calls == 0
