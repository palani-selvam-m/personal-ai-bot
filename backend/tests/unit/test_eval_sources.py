"""The evals are only worth something if their stand-in sources give the right data."""

import json

import pytest

from assistant.infrastructure.agent.specialists import SPECIALISTS
from evals.data import MAILS, day, overdue
from evals.sources import _mail_matches, count_docs, get_list, get_schema

LATE = {
    "status": [
        "in",
        ["Open", "Working", "In Progress", "Pause", "Pending Review", "Leave", "Overdue"],
    ],
    "current_date": ["<", f"{day(0)} 00:00:00"],
}


def test_the_employee_id_finds_every_overdue_task_and_the_email_misses_one():
    by_id = count_docs(doctype="Task", filters={**LATE, "employee": "EMP-0007"})
    by_email = count_docs(
        doctype="Task", filters={**LATE, "employee_email": "asha.verma@example.com"}
    )
    assert by_id["data"]["total"] == len(overdue()) == 13
    assert by_email["data"]["total"] == 12


def test_a_due_date_is_before_a_later_time_of_that_day():
    def due_today(time):
        filters = [["current_date", "<", f"{day(0)} {time}"], ["current_date", ">=", day(0)]]
        return len(get_list(doctype="Task", filters=filters)["data"])

    assert (due_today("00:00:00"), due_today("15:30:00")) == (0, 1)


def test_an_unknown_field_is_an_error():
    assert get_list(doctype="Task", filters={"nope": 1})["code"] == "invalid_input"


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("orion", ["t-orion"]),
        ("from:brightline newer_than:7d", ["t-brightline"]),
        ('"Nova Billing" OR subject:"go-live date"', ["t-orion", "t-nova"]),
        ("{nova orion} -from:tom", ["t-orion"]),
        ("(nova OR orion) older_than:30d", []),
    ],
)
def test_gmail_search_syntax(query, found):
    assert [m["thread_id"] for m in MAILS if _mail_matches(m, query)] == found


def test_the_overdue_filter_worked_out_in_code_finds_exactly_the_overdue_tasks():
    notes = SPECIALISTS["task"].notes
    text = notes({"get_schema": json.dumps(get_schema(doctype="Task"))})
    filters = json.loads(text[text.index("{") : text.rindex("}") + 1])
    found = get_list(doctype="Task", filters={**filters, "employee": "EMP-0007"}, limit=100)
    assert sorted(t["name"] for t in found["data"]) == sorted(overdue())
    assert notes({}) == notes({"get_schema": "Error"}) == ""
