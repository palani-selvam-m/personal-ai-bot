"""What an architecture review asked to be proven."""

import asyncio
import uuid
from contextlib import asynccontextmanager

from assistant.infrastructure.agent.nodes import specialist
from assistant.infrastructure.agent.nodes.route import RouteNode
from tests.unit.company import DEV, ELI, ID, KARTHIK, KUMARESAN, PALANI
from tests.unit.test_agent_graph import FakeMcp, ask, plan  # noqa: F401
from tests.unit.test_chain import Teams, firm  # noqa: F401
from tests.unit.test_requests import company  # noqa: F401

FIRST, FOLLOW_UP = "List Ravi's overdue ERP tasks.", "And what about last week?"


class Jev:
    configured = True

    def __init__(self, chosen=()):
        self.asked, self.chosen = [], list(chosen)

    async def choose(self, question, sources):
        self.asked.append(question)
        return self.chosen or sources


def test_jev_reads_the_last_two_messages_of_the_user():
    jev = Jev()
    said = [("user", "Hello"), ("user", FIRST), ("assistant", "Two."), ("user", FOLLOW_UP)]
    messages = [{"role": role, "content": text} for role, text in said]
    asyncio.run(RouteNode(jev)({"connected": ["erp"], "messages": messages}))
    assert jev.asked == [f"{FIRST}\n{FOLLOW_UP}"]


def test_the_supervisor_brings_back_a_source_that_jev_dropped(ask):  # noqa: F811
    answer = ask(plan("task"), jev=Jev(["gmail"]))
    assert ask.mcp.asked == ["erp"] and "get_list" in answer.text


class FailsOnce(FakeMcp):
    @asynccontextmanager
    async def tools(self, source):
        first = not self.asked
        async with super().tools(source) as found:
            if first:
                raise ConnectionError("for a second")
            yield found


def test_a_connection_that_fails_once_is_tried_again(ask, monkeypatch):  # noqa: F811
    monkeypatch.setattr(specialist, "RETRY_AFTER", 0)
    mcp = FailsOnce()
    answer = ask(plan("task"), mcp=mcp)
    assert mcp.asked == ["erp", "erp"] and answer.warnings == []
    assert "get_list" in answer.text


def test_one_open_part_holds_only_itself(company):  # noqa: F811
    company.bots.gaps = {ELI: "- what the client said"}
    company.bots.settled = {ELI: ["which tasks are overdue"]}
    question = "which tasks are overdue, and what the client said"
    asked = company.ask(KUMARESAN, question, "Eli")
    (said,), (job,) = asked.said, asked.jobs
    assert "eli@x.com says: fine." in said.text and "Still waiting for Eli Thomas" in said.text
    assert job.details.wanted and job.details.wanted != question  # the answered part is marked


def test_the_last_of_66_people_is_found(company):  # noqa: F811
    for number in range(66):
        email = f"person{number}@x.com"
        ID[email] = str(uuid.uuid5(uuid.NAMESPACE_URL, email))
        company.org.put(email, "employee", PALANI, name=f"Person {number}", title=f"Skill{number}xyz")  # noqa: E501
    for number in (0, 65):
        asked = company.ask(KARTHIK, f"Who knows about skill{number}xyz?")
        names = [p.person for job in asked.jobs for p in job.details.people]
        assert f"Person {number}" in [*names, *(s.who for s in asked.said)]


def test_the_limit_of_ai_calls_stops_and_says_who_is_missing(firm):  # noqa: F811
    async def test():
        firm.chain._ai_calls = 4  # enough for one person
        result = await Teams(firm, ELI, DEV, asker=KUMARESAN).passed()
        assert result.done and result.answered and len(firm.bots.asked) == 1
        assert "not asked: the limit for one question" in result.text

    asyncio.run(test())
