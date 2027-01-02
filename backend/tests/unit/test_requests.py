"""One person's bot asking another's. Everything runs on stand-ins; the A2A messages are real."""

import asyncio
import json
import socket
from dataclasses import replace
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from assistant.application.ports.requests import Line
from assistant.application.use_cases import orchestrator as orchestrator_module
from assistant.application.use_cases.ask_people import AskPeople, PeopleQuestion
from assistant.application.use_cases.find_people import FindPeople
from assistant.application.use_cases.orchestrator import Orchestrator, request_id_of
from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.entities.identity import Identity
from assistant.domain.entities.timeline import ref
from assistant.domain.errors import Busy, DomainError
from assistant.domain.policies.access import (
    MAX_FOUND,
    MAX_TALK,
    Outcome,
    Relation,
    RequestType,
    Sharing,
    decide,
)
from assistant.domain.policies.team_chart import ROLES
from assistant.infrastructure.agent.answer_for_others import refusal
from assistant.infrastructure.sources.mcp import McpSources
from assistant.interfaces.http.app import create_app
from tests.conftest import RealServiceError
from tests.unit.company import (
    DEV,
    ELI,
    ID,
    KARTHIK,
    KUMARESAN,
    MIA,
    PALANI,
    RAJ,
    Org,
    PretendBots,
    PretendJev,
    Store,
    now,
)

ERP, TEAMS, MAIL = (
    RequestType.TASK_STATUS,
    RequestType.MESSAGES_SUMMARY,
    RequestType.MAIL_SUMMARY,
)
QUESTION = "Is the banner approved, and is the client portal late?"


class Company:
    """The app with a pretend hierarchy, store and bots."""

    def __init__(self, tmp_path, jev=None, store=None):
        settings = Settings(_env_file=None, data_dir=tmp_path / "data", onboarding_enabled=True)
        self.container = c = build_container(settings)
        self.org, self.store = Org(), store or Store()
        self.bots, self.jev = PretendBots(), jev or PretendJev()
        c.org, c.request_store = self.org, self.store
        c.orchestrator = Orchestrator(self.org, self.store, self.bots)
        self.app = create_app(c)
        self.network = c.network

    def asks(self, user):
        find = FindPeople(self.org, self.store, self.jev)
        return AskPeople(Identity(ID[user], "E-1", user), find, self.store, self.network, now)

    def ask(self, user, question=QUESTION, *names, team=False):
        self.told = []
        return asyncio.run(
            self.asks(user)([PeopleQuestion(question, list(names), team=team)], self.told.append)
        )

    def browser(self, user=None):
        client = TestClient(self.app, base_url="http://localhost", client=("127.0.0.1", 1))
        if user:
            self.container.vault.join(user)
            client.cookies.set("tl_session", self.container.sessions.create(ID[user]))
        return client


@pytest.fixture
def company(tmp_path):
    return Company(tmp_path)


async def drafted(company):
    await asyncio.gather(*company.container.orchestrator._drafts)


# The guard itself


def test_a_test_cannot_reach_a_real_service():
    async def call():
        async with httpx.AsyncClient() as client:
            await client.get("https://api.openai.com/v1/models")

    guard = socket.getaddrinfo.__closure__
    tried = next(c.cell_contents.__closure__ for c in guard if callable(c.cell_contents)
                 and c.cell_contents.__name__ == "check")  # fmt: skip
    tried = next(c.cell_contents for c in tried if isinstance(c.cell_contents, list))
    with pytest.raises(RealServiceError):
        asyncio.run(call())
    with pytest.raises(RealServiceError):
        socket.create_connection(("8.8.8.8", 443), timeout=1)
    assert tried.pop() and tried.pop() and not tried


# Rules


@pytest.mark.parametrize(
    ("relation", "topic", "sharing", "outcome"),
    [
        (Relation.ABOVE, ERP, None, Outcome.ALLOWED),
        (Relation.ABOVE, TEAMS, None, Outcome.NEEDS_OWNER),
        (Relation.ABOVE, MAIL, None, Outcome.NEEDS_OWNER),
        (Relation.ABOVE, MAIL, Sharing.ALLOW, Outcome.ALLOWED),
        (Relation.ABOVE, ERP, Sharing.OFF, Outcome.DENIED),
        (Relation.BELOW, ERP, Sharing.ALLOW, Outcome.DENIED),
        (Relation.BELOW, RequestType.REQUEST_ATTENDANCE, None, Outcome.ALLOWED),
        (Relation.ABOVE, RequestType.APPROVE_ATTENDANCE, None, Outcome.NEEDS_HUMAN),
        (None, ERP, Sharing.ALLOW, Outcome.DENIED),
    ],
)
def test_rules(relation, topic, sharing, outcome):
    assert decide(relation, topic, sharing) is outcome


def test_if_the_chart_cannot_be_read_nobody_gets_in(company):
    async def broken():
        raise DomainError("away")

    company.org.chart = broken
    assert asyncio.run(company.asks(KARTHIK).available()) is False
    reply = asyncio.run(company.network.ask(ID[KARTHIK], company.store.bot(ELI), QUESTION))
    assert reply.state == "refused" and company.bots.asked == []


def test_a_change_of_the_chart_counts_from_the_next_question(company):
    company.ask(KUMARESAN, QUESTION, "Eli")
    assert company.bots.who == [ELI]
    company.org.put(ELI, "employee", PALANI)
    assert "nobody called Eli" in company.ask(KUMARESAN, QUESTION, "Eli").said[0].text
    reply = asyncio.run(company.network.ask(ID[KUMARESAN], company.store.bot(ELI), QUESTION))
    assert reply.state == "refused" and len(company.bots.asked) == 1
    assert "says: fine" in company.ask(PALANI, QUESTION, "Eli").said[0].text


def test_only_who_has_people_below_is_offered_to_ask(company):
    offered = {p: asyncio.run(company.asks(p).available()) for p in (KARTHIK, PALANI, ELI)}
    assert offered == {KARTHIK: True, PALANI: True, ELI: False}


def test_the_team_of_someone_who_left_can_still_be_asked_from_above(company):
    company.org.leaves(KUMARESAN)
    company.ask(KARTHIK, QUESTION, "Eli")
    assert company.bots.who == [ELI]
    assert "nobody called Kumaresan" in company.ask(KARTHIK, QUESTION, "Kumaresan").said[0].text
    reply = asyncio.run(company.network.ask(ID[KUMARESAN], company.store.bot(ELI), QUESTION))
    assert reply.state == "refused"


# Asking, over A2A


def test_the_right_people_are_found_and_nobody_else_is_asked(company):
    asked = company.ask(KARTHIK, "Is the Banner approved, and is the Client portal late?")
    assert company.bots.who == [PALANI]  # Eli is further down, so that waits for the card
    assert company.told == ["Finding the right people", "Asking Palani M"]
    assert {s.who for s in asked.said} == {"Eli Thomas", "Palani M"}
    assert "palani@x.com says: fine." in next(s.text for s in asked.said if s.who == "Palani M")
    assert asked.warnings == []


def test_for_people_further_down_the_user_first_chooses_the_way(company):
    asked = company.ask(KARTHIK, QUESTION, "Eli", "Raj")
    assert company.bots.asked == [] and company.store.requests == {}
    (job,) = asked.jobs
    assert job.title == "Ask about Eli Thomas and Raj Iyer"
    assert (job.details.question, job.details.direct) == (QUESTION, False)
    assert [(p.user_id, p.through) for p in job.details.people] == [
        (ID[ELI], ["Kumaresan S"]), (ID[RAJ], ["Palani M"]),
    ]  # fmt: skip
    assert all("Nothing was asked yet" in s.text and not s.reached for s in asked.said)


def on_card(asked):
    (job,) = asked.jobs
    return job.title, {p.user_id for p in job.details.people}


def test_a_named_lead_is_asked_with_everyone_below(company):
    asked = company.ask(KARTHIK, QUESTION, "Palani", team=True)
    assert company.bots.asked == [] and company.jev.sent == []  # one click first, and no model
    assert on_card(asked) == (
        "Ask Palani M and their team (3 people)", {ID[PALANI], ID[MIA], ID[RAJ]},
    )  # fmt: skip
    (job,) = asked.jobs
    assert job.details.team and not job.details.direct
    assert {p.person: p.through for p in job.details.people} == {
        "Palani M": [], "Mia Rao": ["Palani M"], "Raj Iyer": ["Palani M"],
    }  # fmt: skip
    (said,) = asked.said
    assert "Nothing was asked yet" in said.text and not said.reached


def test_nobody_named_means_all_teams_and_nobody_is_left_out(company):
    title, people = on_card(company.ask(KARTHIK, QUESTION, team=True))
    assert title == "Ask your 2 teams (6 people)" and people == set(ID.values()) - {ID[KARTHIK]}
    assert company.jev.sent == []


def test_a_lead_named_alone_and_someone_without_a_team_are_asked_alone(company):
    asked = company.ask(KARTHIK, QUESTION, "Palani")
    assert asked.jobs == [] and company.bots.who == [PALANI]
    (job,) = company.ask(KARTHIK, QUESTION, "Eli", team=True).jobs  # the model was wrong
    assert not job.details.team and [p.user_id for p in job.details.people] == [ID[ELI]]


def test_a_leads_own_team_is_asked_at_once_each_for_themselves(company):
    asked = company.ask(KUMARESAN, QUESTION, team=True)
    assert asked.jobs == [] and company.bots.who == sorted([DEV, ELI])
    assert all(q.startswith(QUESTION) and "own part" in q for _, _, q, _ in company.bots.asked)


def test_a_team_outside_the_chart_or_too_large_is_not_asked(company, monkeypatch):
    (said,) = company.ask(PALANI, QUESTION, "Karthik", team=True).said
    assert "nobody called Karthik" in said.text
    monkeypatch.setattr("assistant.application.use_cases.find_people.MAX_PEOPLE", 5)
    asked = company.ask(KARTHIK, QUESTION, team=True)
    assert asked.jobs == [] and "at most 5" in asked.said[0].text and company.bots.asked == []


def test_only_what_is_always_shared_is_used_and_the_rest_waits_on_a_card(company):
    company.bots.gaps = {ELI: "- the banner"}
    asked = company.ask(KUMARESAN, QUESTION, "Eli")
    ((owner, asker, question, sources),) = company.bots.asked
    assert (owner, asker, question, sources) == (ELI, "Kumaresan S", QUESTION, {"erp"})
    (job,) = asked.jobs
    assert (job.title, job.details.user_id) == ("Ask Eli Thomas", ID[ELI])
    # The ERP again, because what it gave was held back.
    assert set(job.details.topics) == {ERP, TEAMS, MAIL, RequestType.QUESTION}
    assert "- the banner" in asked.said[0].text and "says" not in asked.said[0].text
    assert "fine" not in repr(company.store.exchanges)
    assert company.store.requests == {}  # not asked before the button


def test_a_complete_answer_needs_no_card(company):
    asked = company.ask(KUMARESAN, QUESTION, "Eli")
    assert asked.jobs == [] and "eli@x.com says" in asked.said[0].text


def test_the_card_puts_the_whole_question_to_the_owner_with_what_was_found(company):
    company.bots.gaps = {ELI: "- the banner"}
    (job,) = company.ask(KUMARESAN, QUESTION, "Eli").jobs

    async def test():
        await company.asks(KUMARESAN).ask_owner(replace(job, id="job-1"))
        await drafted(company)

    asyncio.run(test())
    (request,) = company.store.requests.values()
    assert (request.wanted, request.draft) == ("", "eli@x.com says: fine.")
    assert "Still open:\n- the banner" in request.talk[0].text


def test_what_the_asker_knows_already_is_not_asked(company):
    company.bots.gaps = {ELI: "- the date"}
    item = PeopleQuestion(QUESTION, ["Eli"], "- the date")
    direct = asyncio.run(company.asks(KUMARESAN)([item], lambda _: None))
    assert company.bots.asked[0][2].startswith("Answer only this:\n- the date\n")
    card = direct.jobs[0].details
    assert (card.question, card.wanted) == (QUESTION, "- the date")
    assert direct.said[0].question.endswith(QUESTION)
    (way,) = asyncio.run(company.asks(KARTHIK)([item], lambda _: None)).jobs
    assert (way.details.question, way.details.wanted) == (QUESTION, "- the date")


def test_the_scorer_gets_no_names_or_addresses(company):
    (job,) = company.ask(KARTHIK, "How is the Payments work going?").jobs
    assert [p.user_id for p in job.details.people] == [ID[MIA]]
    sent = json.dumps([q for _, q in company.jev.sent])
    assert "Payments" in sent
    assert not [n for n in ("Mia", "Rao", "Palani", "@") if n in sent]


@pytest.mark.parametrize(
    ("user", "name", "said"),
    [
        (PALANI, "Eli", "I found nobody called Eli"),  # not in Palani's team
        (ELI, "Karthik", "I found nobody called Karthik"),  # nobody asks upwards
        (KARTHIK, "Thomas", "Several people fit Thomas: Eli Thomas (Designer), Dev Thomas"),
        (KARTHIK, "", "I could not tell whose assistant to ask"),
    ],
)
def test_when_it_is_not_clear_who_is_meant_the_user_is_asked(company, user, name, said):
    asked = company.ask(user, "What about the weather?", *([name] if name else []))
    assert said in asked.said[0].text
    assert company.bots.asked == [] and asked.jobs == []


def test_the_entrance_refuses_even_if_the_search_went_wrong(company):
    for requester, owner in [(PALANI, ELI), (ELI, KARTHIK), ("stranger@x.com", ELI), (ELI, ELI)]:
        asker, bot = ID.get(requester, requester), company.store.bot(owner)
        reply = asyncio.run(company.network.ask(asker, bot, QUESTION))
        assert reply.state == "refused"
    assert company.bots.asked == []
    assert {outcome for *_, outcome in company.store.log} == {"denied"}


def test_if_the_sharing_choices_cannot_be_read_nobody_gets_in(company):
    async def broken(owner):
        raise DomainError("away")

    company.store.sharing = broken
    asked = company.ask(KUMARESAN, QUESTION, "Eli")
    assert "not shared" in asked.said[0].text and company.bots.asked == []


def test_nothing_is_asked_when_nothing_is_shared(company):
    company.store.choices[ID[ELI]] = dict.fromkeys((ERP, TEAMS, MAIL), Sharing.OFF)
    asked = company.ask(KUMARESAN, QUESTION, "Eli")
    assert "not shared" in asked.said[0].text
    assert (company.bots.asked, asked.jobs) == ([], [])


@pytest.mark.parametrize("useful", [(TEAMS,), (TEAMS, MAIL)])
def test_if_only_what_is_never_shared_could_tell_nobody_is_asked(company, useful):
    async def fits(question, topics):
        return [t for t in topics if t in useful]

    company.bots.useful = fits
    company.store.choices[ID[ELI]] = {ERP: Sharing.ASK, TEAMS: Sharing.OFF}
    asked = company.ask(KUMARESAN, QUESTION, "Eli")
    if MAIL in useful:  # they can still allow this one
        assert len(asked.jobs) == 1
        return
    assert asked.jobs == [] and company.bots.asked == []
    assert "because Teams is not shared" in asked.said[0].text
    assert company.store.log[-1][-1] == "denied"


def test_what_is_switched_off_is_named_as_the_reason(company):
    company.store.choices[ID[ELI]] = {TEAMS: Sharing.OFF}
    asked = company.ask(KUMARESAN, QUESTION, "Eli")
    assert any("Teams is set to" in w and "Eli" in w for w in asked.warnings)
    assert all("teams" not in sources for *_, sources in company.bots.asked)


def test_without_jev_people_must_be_named(tmp_path):
    company = Company(tmp_path, PretendJev(configured=False))
    assert "Tell me the name" in company.ask(KUMARESAN).said[0].text
    company.ask(KUMARESAN, QUESTION, "eli")
    assert company.bots.who == [ELI]


def test_when_jev_is_away_it_says_so(tmp_path):
    asked = Company(tmp_path, PretendJev(fails=True)).ask(KARTHIK)
    assert "Tell me the name" in asked.said[0].text
    assert asked.warnings == ["Jev could not choose: away"]


def test_at_most_five_people_are_asked(tmp_path):
    company = Company(tmp_path)
    for person in company.store.bots:
        asyncio.run(company.store.save_profile(person, "", "", ["Banner"]))
    asked = company.ask(KARTHIK, "How is the Banner going?")
    ways = [job.details for job in asked.jobs if hasattr(job.details, "people")]
    further = [p for way in ways for p in way.people]
    assert len(company.bots.who) + len(further) == MAX_FOUND
    assert "Only 5 people were asked" in asked.warnings[0]


def test_one_bot_failing_leaves_the_others(company, monkeypatch):
    async def slow():
        await asyncio.sleep(5)

    monkeypatch.setattr(orchestrator_module, "ANSWER_TIME", timedelta(seconds=0.2))
    company.bots.fails = {ELI: [slow], DEV: [None]}
    asked = company.ask(KUMARESAN, QUESTION, "Eli", "Dev")
    texts = {s.who: s.text for s in asked.said}
    assert "gave no answer" in texts["Eli Thomas"]
    assert "dev@x.com says" in texts["Dev Thomas"]
    assert asked.warnings == ["Eli Thomas: The assistant took too long."]


def test_someone_who_has_not_joined_or_connected_anything(tmp_path):
    company = Company(tmp_path, store=Store(joined=(KUMARESAN, ELI)))
    company.bots.sources[ELI] = set()
    asked = company.ask(KUMARESAN, QUESTION, "Eli", "Dev")
    assert "nothing was shared yet" in asked.said[0].text
    assert [job.title for job in asked.jobs] == ["Ask Eli Thomas"]  # they can still say it
    assert "does not use the assistant yet" in asked.said[1].text
    assert asked.warnings == ["Eli Thomas: ERP is not connected."]


# Passes


async def call(company, bot, given, path="message:send", **body):
    transport = httpx.ASGITransport(app=company.app)
    message = {"messageId": "1", "role": "ROLE_USER", "parts": [{"text": "status?"}]}
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as http:
        headers = {"A2A-Version": "1.0", "Authorization": f"Bearer {given}"}
        return await http.post(f"/a2a/{bot}/{path}", json={"message": message}, headers=headers)


def test_a_pass_is_for_one_bot_one_minute_and_one_use(company, monkeypatch):
    async def test():
        passes, eli = company.container.passes, company.store.bot(ELI)
        good = passes.issue(ID[KUMARESAN], eli)
        assert (await call(company, eli, good)).status_code == 200
        assert (await call(company, eli, good)).status_code == 400  # used
        other = passes.issue(ID[KUMARESAN], company.store.bot(DEV))
        assert (await call(company, eli, other)).status_code == 400
        for forged in ("", "nonsense", company.container.sessions.create(ID[KUMARESAN])):
            assert (await call(company, eli, forged)).status_code == 400
        old = passes.issue(ID[KUMARESAN], eli)
        monkeypatch.setattr("assistant.infrastructure.a2a.passes.SECONDS", -1)
        assert (await call(company, eli, old)).status_code == 400
        assert company.container.sessions.user(passes.issue(ID[KUMARESAN], eli)) is None

    asyncio.run(test())
    assert len(company.bots.asked) == 1


def test_the_card_is_a_valid_a2a_card_and_names_nobody(company):
    card = company.browser().get(f"/a2a/{company.store.bot(ELI)}/.well-known/agent-card.json")
    assert card.json()["supportedInterfaces"][0]["protocolVersion"] == "1.0"
    assert "Eli" not in card.text and "@" not in card.text


def test_the_entrance_is_closed_to_other_computers_and_without_sign_in(company, tmp_path):
    address = f"/a2a/{company.store.bot(ELI)}/.well-known/agent-card.json"
    away = TestClient(company.app, base_url="http://localhost", client=("10.0.0.5", 1))
    assert away.get(address).status_code == 403
    assert company.browser().get(address, headers={"x-forwarded-for": "1.2.3.4"}).status_code == 403
    single = create_app(build_container(Settings(_env_file=None, data_dir=tmp_path)))
    assert TestClient(single, base_url="http://localhost").get(address).status_code == 404


# Questions that the owner decides on


def waiting_question(company, key="job-1", user=KUMARESAN, topics=(TEAMS,)):
    return company.network.ask_owner(ID[user], company.store.bot(ELI), QUESTION, list(topics), key)


def test_nothing_leaves_before_the_owner_sends_and_then_exactly_their_text(company):
    async def test():
        first = await waiting_question(company)
        await drafted(company)
        assert (first.state, first.text) == ("waiting", "")
        assert (await waiting_question(company)).text == ""  # looking again
        (request,) = company.store.requests.values()
        assert company.bots.asked == [(ELI, "Kumaresan S", QUESTION, {"teams"})]  # once
        assert request.draft == "eli@x.com says: fine."

        decide = company.container.orchestrator.decide
        for wrong in (KUMARESAN, DEV):
            with pytest.raises(DomainError):
                await decide(ID[wrong], request.id, True, "yes")
        with pytest.raises(DomainError):
            await decide(ID[ELI], request.id, True, "  ")
        await decide(ID[ELI], request.id, True, "My own words.")
        with pytest.raises(DomainError):
            await decide(ID[ELI], request.id, True, "again")
        assert (await waiting_question(company)).text == "My own words."
        kept = company.store.requests[request.id]
        assert (kept.question, kept.draft) == ("", "")

        await company.network.withdraw(ID[KUMARESAN], company.store.bot(ELI), "job-1")
        assert company.store.requests[request.id].answer == ""

    asyncio.run(test())


@pytest.mark.parametrize("send", [True, False])
def test_the_asker_is_told_at_once_and_a_failure_there_changes_nothing(company, send):
    told = []

    async def tell(asker, request_id):
        told.append((asker, request_id))
        raise ConnectionError("away")

    async def test():
        orchestrator = Orchestrator(company.org, company.store, company.bots, tell)
        company.container.orchestrator = orchestrator
        await waiting_question(company)
        await drafted(company)
        (request,) = company.store.requests.values()
        with pytest.raises(DomainError):
            await orchestrator.decide(ID[DEV], request.id, send, "No.")
        assert told == []
        await orchestrator.decide(ID[ELI], request.id, send, "Yes.")
        await asyncio.gather(*orchestrator._telling)
        assert told == [(ID[KUMARESAN], request.id)]
        assert company.store.requests[request.id].status == ("answered" if send else "rejected")

    asyncio.run(test())


def test_only_the_job_that_asked_is_woken(company, monkeypatch):
    looked = []

    class Jobs:
        async def answered(self, is_it, now):
            looked.append([is_it("job-1"), is_it("job-2")])

    async def jobs_of(asker):
        return Jobs() if asker == ID[KARTHIK] else None

    monkeypatch.setattr(company.container, "jobs_of", jobs_of)
    tell = company.container.tell_asker
    asyncio.run(tell(ID[KARTHIK], request_id_of(ID[KARTHIK], "job-1")))
    asyncio.run(tell(ID[DEV], request_id_of(ID[KARTHIK], "job-1")))  # may not use the app now
    assert looked == [[True, False]]


def test_declined_and_withdrawn(company):
    async def test():
        await waiting_question(company, "a")
        await waiting_question(company, "b")
        await drafted(company)
        a, b = (request_id_of(ID[KUMARESAN], key) for key in "ab")
        await company.container.orchestrator.decide(ID[ELI], a, False)
        assert (await waiting_question(company, "a")).state == "refused"
        await company.network.withdraw(ID[KUMARESAN], company.store.bot(ELI), "b")
        await company.network.withdraw(ID[KUMARESAN], company.store.bot(ELI), "never asked")
        with pytest.raises(DomainError):  # too late to answer
            await company.container.orchestrator.decide(ID[ELI], b, True, "yes")
        assert (await waiting_question(company, "b")).state == "failed"

    asyncio.run(test())


def test_nobody_else_can_look_at_a_question(company):
    async def test():
        await waiting_question(company)
        orchestrator, wanted = company.container.orchestrator, request_id_of(ID[KUMARESAN], "job-1")
        eli, dev = company.store.bot(ELI), company.store.bot(DEV)
        assert await orchestrator.standing(ID[KUMARESAN], eli, wanted)
        assert await orchestrator.standing(ID[KARTHIK], eli, wanted) is None
        assert await orchestrator.standing(ID[KUMARESAN], dev, wanted) is None
        assert (await waiting_question(company, user=PALANI)).state == "refused"

    asyncio.run(test())


def test_what_the_owner_never_shares_cannot_be_asked_for(company):
    company.store.choices[ID[ELI]] = {TEAMS: Sharing.OFF}
    reply = asyncio.run(waiting_question(company, topics=(TEAMS, RequestType.APPROVE_ATTENDANCE)))
    assert reply.state == "refused" and not company.store.requests


def test_without_a_draft_the_owner_can_still_answer(company):
    async def test():
        company.bots.fails = {ELI: [DomainError("no ERP")]}
        await waiting_question(company)
        await drafted(company)
        (request,) = company.store.requests.values()
        assert (request.status, request.draft) == ("pending", "")
        assert "write the answer yourself" in request.note

    asyncio.run(test())


@pytest.mark.parametrize(
    "problem", [Busy("limit"), DomainError("too long"), TimeoutError(), ValueError()]
)
def test_nothing_is_tried_again_by_itself_because_it_costs_tokens(company, problem):
    async def test():
        company.bots.fails = {ELI: [problem]}
        await waiting_question(company)
        await drafted(company)
        (request,) = company.store.requests.values()
        assert (request.status, request.draft) == ("pending", "")
        assert "Try again" in request.note
        assert len(company.bots.asked) == 1

    asyncio.run(test())


def test_only_the_owner_can_have_the_draft_written_again(company):

    async def test():
        company.bots.fails = {ELI: [Busy("limit")]}
        await waiting_question(company)
        await drafted(company)
        (request,) = company.store.requests.values()
        assert "away or at its limit" in request.note and request.draft == ""
        address = f"/api/requests/{request.id}/draft"
        redraft = company.container.orchestrator.redraft
        for wrong in (KUMARESAN, DEV):
            with pytest.raises(DomainError):
                await redraft(ID[wrong], request.id)
        await redraft(ID[ELI], request.id)
        with pytest.raises(DomainError):  # it is being written already
            await redraft(ID[ELI], request.id)
        await drafted(company)
        kept = company.store.requests[request.id]
        assert (kept.status, kept.draft) == ("pending", "eli@x.com says: fine.")
        assert (await waiting_question(company)).text == ""  # nothing was sent
        return address

    address = asyncio.run(test())
    assert company.browser().post(address).status_code == 401


# The owner and their assistant


def pending(company):
    (request,) = company.store.requests.values()
    return request


async def said(company, text, draft=None):
    request = pending(company)
    talk = company.container.orchestrator.talk
    await talk(ID[ELI], request.id, text, request.draft if draft is None else draft)
    await drafted(company)
    return pending(company)


def test_the_owner_and_their_assistant_work_the_answer_out(company):
    async def test():
        company.bots.gaps = {ELI: "- the client portal"}
        await waiting_question(company)
        await drafted(company)
        opening = pending(company).talk[0].text
        assert opening.startswith("I looked in your Teams. The answer below is what I found.")
        assert "Still open:\n- the client portal" in opening
        company.store.choices[ID[ELI]] = {MAIL: Sharing.OFF}
        request = await said(company, "Late by a week.", "The banner is fine.")
        assert request.draft == "The banner is fine. Late by a week."
        assert [line.by for line in request.talk] == ["assistant", "owner", "assistant"]
        owner, asker, question, _, _, sources = company.bots.told[0]
        assert (owner, asker, question) == (ELI, "Kumaresan S", QUESTION)
        assert sources == {"erp", "teams"}  # never what they switched off
        # Nothing of it is known outside.
        reply = await waiting_question(company)
        assert (reply.state, reply.text) == ("waiting", "")
        assert "week" not in repr(company.store.exchanges) + repr(company.store.log)
        decide = company.container.orchestrator.decide
        await decide(ID[ELI], request.id, True, request.draft)
        assert pending(company).talk == [] and pending(company).wanted == ""

    asyncio.run(test())


def test_only_the_owner_can_talk_and_only_ten_times(company):
    async def test():
        await waiting_question(company)
        await drafted(company)
        talk, number = company.container.orchestrator.talk, pending(company).id
        for wrong in (KUMARESAN, DEV):
            with pytest.raises(DomainError):
                await talk(ID[wrong], number, "Hello", "")
        with pytest.raises(DomainError):
            await talk(ID[ELI], number, "  ", "")
        for n in range(MAX_TALK):
            await said(company, f"fact {n}")
        with pytest.raises(DomainError, match="last message"):
            await said(company, "one more")
        assert len(company.bots.told) == MAX_TALK
        return f"/api/requests/{number}/talk"

    address = asyncio.run(test())
    body = {"text": "Hello", "draft": ""}
    assert company.browser().post(address, json=body).status_code == 401
    assert company.browser(KUMARESAN).post(address, json=body).status_code == 400
    (item,) = company.browser(ELI).get("/api/requests").json()["pending"]
    assert item["left"] == 0 and item["talk"][1] == {"by": "owner", "text": "fact 0"}
    assert "fact" not in company.browser(KUMARESAN).get("/api/requests").text


def test_when_the_ai_is_away_the_words_of_the_owner_are_kept_for_another_try(company):
    async def test():
        await waiting_question(company)
        await drafted(company)
        company.bots.fails = {ELI: [Busy("limit")]}
        request = await said(company, "Late by a week.", "Fine.")
        assert (request.status, request.draft) == ("pending", "Fine.")
        assert "Try again" in request.note and request.talk[-1].text == "Late by a week."
        await company.container.orchestrator.redraft(ID[ELI], request.id)
        await drafted(company)
        assert pending(company).draft == "Fine. Late by a week."
        assert company.bots.told[-1][3][-1] == "Late by a week."

    asyncio.run(test())


def test_sending_while_the_assistant_works_counts_and_its_draft_is_dropped(company):
    async def test():
        async def slow():
            await asyncio.sleep(0.05)

        await waiting_question(company)
        await drafted(company)
        company.bots.fails = {ELI: [slow]}
        orchestrator, number = company.container.orchestrator, pending(company).id
        await orchestrator.talk(ID[ELI], number, "Late.", "")
        with pytest.raises(DomainError):  # one at a time
            await orchestrator.talk(ID[ELI], number, "And?", "")
        await orchestrator.decide(ID[ELI], number, True, "Sent.")
        await drafted(company)
        request = pending(company)
        assert (request.status, request.answer, request.draft) == ("answered", "Sent.", "")
        assert request.talk == []

    asyncio.run(test())


def test_a_message_goes_on_after_a_restart(company):
    async def test():
        await waiting_question(company)
        await drafted(company)
        request = pending(company)
        lines = [*request.talk, Line("owner", "Late.")]
        await company.store.tell(ID[ELI], request.id, lines, "Fine.")  # and the app stops
        again = Orchestrator(company.org, company.store, company.bots)
        await again.resume()
        await asyncio.gather(*again._drafts)
        assert pending(company).draft == "Fine. Late."

    asyncio.run(test())


def test_looking_again_searches_everywhere_the_owner_allows(company):
    async def test():
        company.bots.gaps, company.bots.empty = {ELI: "- all"}, {ELI}
        await waiting_question(company)
        await drafted(company)
        assert pending(company).draft == ""  # never "I cannot see it"
        assert "I found nothing" in pending(company).talk[0].text
        company.bots.failed = {ELI: ["teams"]}
        await company.container.orchestrator.redraft(ID[ELI], pending(company).id)
        await drafted(company)
        said = pending(company).talk[-1].text
        assert said.startswith("I looked in your ERP and mail.")  # not where it could not
        assert "Teams could not be read." in said
        company.bots.gaps, company.bots.empty = {}, set()
        await company.container.orchestrator.redraft(ID[ELI], pending(company).id)
        await drafted(company)
        assert company.bots.asked[-1][3] == {"erp", "teams", "gmail"}
        assert "says: fine" in pending(company).draft

    asyncio.run(test())


def test_a_draft_goes_on_after_a_restart(company):
    async def test():
        await company.store.create("1", ID[KUMARESAN], ID[ELI], [TEAMS], QUESTION)
        again = Orchestrator(company.org, company.store, company.bots)
        await again.resume()
        await asyncio.gather(*again._drafts)
        assert company.store.requests["1"].status == "pending"

    asyncio.run(test())


# The page


def test_the_owner_sees_and_answers_on_the_page(company):
    with company.browser(ELI) as eli:

        async def ask():
            await waiting_question(company)

        eli.portal.call(ask)
        page = eli.get("/api/requests").json()
        (item,) = page["pending"]
        assert (item["from"], item["question"]) == ("Kumaresan S", QUESTION)
        assert item["from_role"] == ROLES[company.org.now.places[ID[KUMARESAN]].role]
        assert page["sharing"] == {
            "task_status": "allow",
            "messages_summary": "ask",
            "mail_summary": "ask",
        }
        address = f"/api/requests/{item['id']}"
        body = {"send": True, "text": "Yes."}
        assert company.browser(KUMARESAN).post(address, json=body).status_code == 400
        assert company.browser().post(address, json=body).status_code == 401
        assert eli.post(address, json=body).status_code == 204
        page = eli.get("/api/requests").json()
        assert page["pending"] == []
        assert page["log"][-1]["role"] == item["from_role"]
        assert page["log"][-1]["outcome"] == "answered" and "Yes." not in json.dumps(page)
        (line,) = page["log"]  # the same one from asking to sending
        kept = f"/api/requests/log/{line['id']}"
        said = eli.get(kept).json()
        way = [(s["kind"], s["to"], s["to_me"]) for s in said.pop("steps")]
        assert said == {"question": QUESTION, "answer": "Yes.", "note": ""}
        assert way == [
            ("received", "Kumaresan S", False),
            ("put", "Eli Thomas", True),
            ("sent", "Kumaresan S", False),
        ]
        assert company.browser(KUMARESAN).get(kept).status_code == 404
        assert company.browser().get(kept).status_code == 401


def test_a_timeline_has_everyones_picture(company, monkeypatch):
    async def picture(_, employee_id):
        return (b"picture", "image/png") if employee_id == f"E-{ELI}" else None

    monkeypatch.setattr(McpSources, "team_photo", picture)
    monkeypatch.setattr(McpSources, "configured", ["erp"])
    found = company.browser(KUMARESAN).get(f"/api/requests/photos/{ref(ID[ELI])}")
    assert (found.content, found.headers["content-type"]) == (b"picture", "image/png")
    for unknown in (ref(ID[DEV]), ID[ELI], "nobody"):
        assert company.browser(KUMARESAN).get(f"/api/requests/photos/{unknown}").status_code == 404
    assert company.browser().get(f"/api/requests/photos/{ref(ID[ELI])}").status_code == 401


def test_one_line_for_a_question_leads_to_what_was_said(company):
    company.store.choices[ID[ELI]] = {MAIL: Sharing.ALLOW, TEAMS: Sharing.OFF}
    company.ask(KUMARESAN, QUESTION, "Eli")
    company.store.choices[ID[ELI]] = dict.fromkeys((ERP, TEAMS, MAIL), Sharing.OFF)
    company.ask(KUMARESAN, "And now?", "Eli")
    eli = company.browser(ELI)
    refused, answered = eli.get("/api/requests").json()["log"]
    assert (refused["outcome"], answered["outcome"]) == ("denied", "allowed")
    assert "task_status" in answered["requests"]
    said = eli.get(f"/api/requests/log/{answered['id']}").json()
    assert said["question"] == QUESTION and "says: fine" in said["answer"]
    assert "Teams is set to" in said["note"]
    said = eli.get(f"/api/requests/log/{refused['id']}").json()
    assert (said["question"], said["answer"]) == ("And now?", "")


def test_sharing_is_the_signed_in_users_own(company):
    body = {"request": "task_status", "choice": "off", "owner": ID[DEV]}
    assert company.browser(ELI).put("/api/requests/sharing", json=body).status_code == 204
    assert company.store.choices == {ID[ELI]: {ERP: Sharing.OFF}}
    body["request"] = "approve_attendance"
    assert company.browser(ELI).put("/api/requests/sharing", json=body).status_code == 400


# What a bot may look up for someone else


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("get_current_user", {}),
        ("get_schema", {"doctype": "Task"}),
        ("get_list", {"doctype": "Employee", "filters": {"user_id": "me"}, "fields": ["name"]}),
        ("get_list", {"doctype": "Task", "filters": [["status", "=", "Open"]], "fields": ["*"]}),
        ("get_list", {"doctype": "Task", "filters": ["Task", "status", "in", ["Open"]]}),
        ("get_list", {"doctype": "Task", "order_by": "modified desc", "limit": 5, "start": None}),
        ("count_docs", {"doctype": "Task", "group_by": "status"}),
        ("get_doc", {"doctype": "Project", "name": "P-1"}),
        ("get_list", {"doctype": "Leave Application", "fields": ["employee_name", "from_date"],
                      "filters": [["status", "=", "Approved"]]}),
    ],
)
def test_allowed_lookups(tool, args):
    assert refusal(tool, args) == ""


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("get_list", {"doctype": "Leave Application"}),
        ("get_list", {"doctype": "Leave Application", "fields": ["*"]}),
        ("get_list", {"doctype": "Leave Application", "fields": ["name", "description"]}),
        ("get_list", {"doctype": "Leave Application", "fields": ["leave_balance"]}),
        ("count_docs", {"doctype": "Leave Application", "filters": {"leave_type": "Sick"}}),
        ("get_doc", {"doctype": "Leave Application", "name": "L-1"}),
        ("get_list", {"doctype": "Sales Invoice"}),
        ("get_doc", {"doctype": "Employee", "name": "E-1"}),
        ("get_schema", {"doctype": "Employee"}),
        ("count_docs", {"doctype": "Employee", "filters": {"salary": [">", 5]}}),
        ("get_list", {"doctype": "Employee"}),
        ("get_list", {"doctype": "Employee", "fields": ["*"]}),
        ("get_list", {"doctype": "Employee", "fields": ["name", "ctc"]}),
        ("get_list", {"doctype": "Employee", "fields": ["name"], "filters": [["ctc", ">", 5]]}),
        ("get_list", {"doctype": "Employee", "fields": ["name"], "or_filters": [["ctc", ">", 5]]}),
        ("get_list", {"doctype": "Employee", "fields": ["name"], "order_by": "ctc"}),
        ("get_list", {"doctype": "Task", "fields": ["employee.ctc"]}),
        ("get_list", {"doctype": "Task", "fields": ["(select 1)"]}),
        ("get_list", {"doctype": "Task", "filters": [["Employee", "ctc", ">", 5]]}),
        ("get_list", {"doctype": "Task", "filters": "ctc"}),
        ("get_list", {"doctype": "Task", "order_by": "(select 1)"}),
        ("get_list", {"doctype": "Task", "parent": "x"}),
        ("get_list", {}),
    ],
)
def test_refused_lookups(tool, args):
    assert refusal(tool, args)


def test_a_question_waits_for_one_day_unless_the_user_says_otherwise(company):
    company.bots.gaps = {ELI: "- all"}
    (job,) = company.ask(KUMARESAN, QUESTION, "Eli").jobs
    assert timedelta(hours=23) < job.details.deadline - now() <= timedelta(days=2)  # never a Sunday
    assert job.details.hours == 24
    assert isinstance(job.details.deadline, datetime) and RAJ not in company.bots.who
