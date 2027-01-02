"""What the model can prepare, and that preparing is all it can do."""

import asyncio
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from assistant.application.ports.jobs import Refused
from assistant.domain.entities.job import Poll
from assistant.domain.errors import DomainError
from assistant.infrastructure.agent.follow_up import (
    find_person,
    question_tool,
    regular_job,
    watch_tool,
)
from assistant.infrastructure.sources import teams_messages
from assistant.infrastructure.sources.erp_actions import ErpRecords
from assistant.infrastructure.sources.teams_messages import TeamsMessenger
from evals.data import task
from evals.sources import _tool, erp_tools

ZONE = ZoneInfo("Asia/Kolkata")


def next_monday(hour):
    now = datetime.now(ZONE)
    day = now + timedelta(days=7 - now.weekday())
    return f"{day:%Y-%m-%d}T{hour:02}:00"


def teams(*titles, kind="one-on-one"):
    def teams_find_chat(query, type):
        assert type == "chat"
        found = [t for t in titles if query in t.lower()]
        return {"chats": [{"id": f"19:{t}", "title": t, "type": kind} for t in found]}

    return [_tool(teams_find_chat, "Find")]


def ask(tools, prepared, said="Ask Ravi", **changes):
    args = {
        "people": ["Ravi"],
        "message": "How far is it?",
        "reminders": [],
        "deadline": "",
        "topic": "the login page",
        **changes,
    }
    return asyncio.run(question_tool(tools, prepared, ZONE, said).ainvoke(args))


def test_a_question_is_put_on_the_card_with_the_name_from_teams():
    prepared = []
    reminder = {"at": next_monday(22), "text": "Any news?"}
    reply = ask(teams("Ravi Kumar", "Aravind Rao"), prepared, reminders=[reminder])
    assert "On the card, not sent yet. To: Ravi Kumar." in reply
    (job,) = prepared
    assert (job.title, job.status) == ("Ask about the login page", "waiting")
    (planned,) = job.details.reminders
    assert (planned.at.weekday(), planned.at.hour) == (1, 9)  # 22:00 is too late in the day
    assert planned.at < job.details.deadline


@pytest.mark.parametrize(
    ("people", "problem"),
    [
        (["Ravi"], "Ravi Kumar, Ravi Shankar. Ask the user"),
        (["Ravi Kumar", "Zoe"], "No one-to-one chat in Teams with Zoe."),
        ([], "Select at least one"),
    ],
)
def test_nothing_is_prepared_if_it_is_unclear_who_is_meant(people, problem):
    prepared = []
    reply = ask(teams("Ravi Kumar", "Ravi Shankar"), prepared, people=people)
    assert reply.startswith("Not prepared.") and problem in reply
    assert prepared == []


def test_the_model_cannot_choose_between_people_the_user_did_not_tell_apart():
    tools = teams("Ravi Kumar", "Ravi Shankar", "Meena Iyer")
    prepared = []
    reply = ask(tools, prepared, said="Ask Ravi's opinion", people=["Ravi Kumar"])
    assert "Ravi Kumar, Ravi Shankar" in reply and prepared == []
    ask(tools, prepared, said="Ask Ravi\nI mean Kumar", people=["Ravi Kumar"])
    ask(tools, prepared, said="Ask Meena", people=["Meena Iyer"])
    ask(tools, prepared, said="Ask everyone who is late", people=["Ravi Shankar"])
    asked = [person.name for job in prepared for person in job.details.people]
    assert asked == ["Ravi Kumar", "Meena Iyer", "Ravi Shankar"]


def test_names_are_matched_by_whole_words_first():
    def find(name, *titles, **options):
        tools = {t.name: t for t in teams(*titles, **options)}
        return asyncio.run(find_person(tools, name)).name

    assert find("Ravi", "Ravichandran S", "Ravi Kumar") == "Ravi Kumar"
    assert find("ravi k", "Ravi Kumar", "Ravi Shankar") == "Ravi Kumar"
    assert find("Ravi Kumar", "Ravi Kumar", "Ravi Kumar S") == "Ravi Kumar"
    assert find("Meena Iyer Subramanian", "Meena Iyer", "Meena Rao") == "Meena Iyer"
    for name, title in (("Avi", "Ravi Kumar"), ("Ravi Kumar", "Ravi"), ("Ravi S", "Ravi Kumar")):
        with pytest.raises(DomainError):
            find(name, title)
    with pytest.raises(DomainError):
        find("Ravi", "Ravi Kumar", kind="group")


def watch(prepared, **changes):
    args = {
        "doctype": "Task",
        "record": task("Nova payment retries"),
        "states": ["completed"],
        "until": "",
        "only_at_end": False,
        **changes,
    }
    return asyncio.run(watch_tool(erp_tools(), prepared, ZONE).ainvoke(args))


def test_a_watch_uses_the_erps_own_states():
    prepared = []
    assert "On the card" in watch(prepared)
    assert prepared[0].details.targets == ["Completed"]
    assert "There is no state Finished. Use: Open" in watch(prepared, states=["Finished"])
    assert "not found" in watch(prepared, record="TASK-9")
    assert "Only a Task" in watch(prepared, doctype="Employee")
    assert "14 days" in watch(prepared, until="2099-01-01T10:00")
    assert "Say when" in watch(prepared, only_at_end=True)
    now = str(asyncio.run(ErpRecords(FakeErpServer()).state(prepared[0].details)))
    assert "nothing to wait for" in watch(prepared, states=[now.split(" / ")[0]])
    assert len(prepared) == 1


class FakeErpServer:
    def tools_for_actions(self, server, names):
        return _Opened([t for t in erp_tools() if t.name in names])


class _Opened:
    def __init__(self, tools):
        self._tools = tools

    async def __aenter__(self):
        return self._tools

    async def __aexit__(self, *_):
        return False


def test_the_closest_timing_that_is_allowed_is_prepared():
    now = datetime.now(ZONE)
    tonight = now + timedelta(hours=5)
    job, changed = regular_job(Poll("Any wishes?", every=60, until=tonight), "Birthday wishes", now)
    assert (job.title, job.details.until, changed) == ("Birthday wishes", tonight, "")
    job, changed = regular_job(Poll("Any wishes?", every=1), " ", now)
    assert (job.title, job.details.every) == ("Regular check", 15)
    assert "15 minutes" in changed
    assert timedelta(days=13) < job.details.until - now < timedelta(days=14)
    far = Poll("Any mail?", cron=["0 9-18 * * *"], until=now + timedelta(days=90))
    job, changed = regular_job(far, "Mail", now)
    assert "14 days" in changed
    weekly = Poll("What is overdue?", cron=["0 10 * * 1"], timing="every Monday at 10")
    assert regular_job(weekly, "Overdue", now)[0].details == weekly  # goes on without an end
    with pytest.raises(DomainError):
        regular_job(Poll("What is overdue?", cron=["10:00"]), "", now)


class FakeTeamsServer:
    """The real tools' names, inputs and reply shapes."""

    def __init__(self, reply):
        self.reply = reply
        self.sent = []

    def tools_for_actions(self, server, names):
        assert (server, names) == ("teams", {"teams_send_message", "teams_get_messages"})

        def teams_send_message(**args):
            self.sent.append(args)
            return self.reply

        def teams_get_messages(conversationId, since, limit):  # noqa: N803
            def message(i, mine, minute, **more):
                time = f"2027-01-04T05:{minute}:00.000Z"
                return {"id": i, "isMine": mine, "time": time, "text": i, **more}

            return [message("b", False, 31), message("c", False, 32, kind="call"),
                    message("a", True, 30)]  # fmt: skip

        return _Opened([_tool(teams_send_message, "Send"), _tool(teams_get_messages, "Read")])


def test_the_text_is_sent_exactly_as_confirmed(monkeypatch):
    monkeypatch.setattr(teams_messages, "PAUSE", 0)

    async def test():
        server = FakeTeamsServer({"sent": True, "clientmessageid": "1"})
        async with TeamsMessenger(server).open() as chats:
            await chats.send("19:ravi", "Hi Ravi")
            since = datetime(2027, 1, 4, tzinfo=ZONE)
            read = await chats.messages("19:ravi", since)
        assert server.sent == [
            {"conversationId": "19:ravi", "text": "Hi Ravi", "mentionRecipient": False}
        ]
        assert [(m.text, m.mine) for m in read] == [("a", True), ("b", False)]  # calls left out

        async with TeamsMessenger(FakeTeamsServer("odd")).open() as chats:
            with pytest.raises(DomainError) as unclear:
                await chats.send("19:ravi", "Hi")
        assert not isinstance(unclear.value, Refused)

    asyncio.run(test())


@pytest.mark.parametrize(
    ("answer", "certain"),
    [
        ("Teams API POST /v1/x failed (403): no", True),
        ("Not signed in. Call teams_login first.", True),
        ("Teams API POST /v1/x failed (502): bad gateway", False),
        ("fetch failed", False),
    ],
)
def test_only_a_clear_refusal_counts_as_not_sent(answer, certain):
    from langchain_core.tools import StructuredTool, ToolException

    async def fail(**_):
        raise ToolException(answer)

    schema = {"type": "object", "properties": {}, "additionalProperties": True}
    tool = StructuredTool(
        name="teams_send_message", description="Send", args_schema=schema, coroutine=fail
    )
    tool.handle_tool_error = True
    chats = teams_messages.TeamsChats({"teams_send_message": tool})
    with pytest.raises(DomainError) as error:
        asyncio.run(chats.send("19:ravi", "Hi"))
    assert isinstance(error.value, Refused) == certain
    assert json.dumps(answer)[1:20] in json.dumps(str(error.value))
