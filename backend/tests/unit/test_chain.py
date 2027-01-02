"""A question passed along the team chart, over the real A2A entrance and with pretend bots."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from assistant.application import tracing
from assistant.application.patience import waiting
from assistant.application.tracing import Tracer
from assistant.application.use_cases import orchestrator
from assistant.application.use_cases.manage_jobs import ManageJobs
from assistant.application.use_cases.orchestrator import Orchestrator, request_id_of
from assistant.application.use_cases.run_chain import RunChain
from assistant.application.use_cases.run_jobs import RunJobs
from assistant.domain.entities.job import Chain as Way
from assistant.domain.entities.job import Job, Target
from assistant.domain.entities.timeline import ref, shown
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import MAX_WORKING, RequestType, Sharing
from assistant.domain.policies.goal import REST
from assistant.interfaces.http.routes.jobs import as_dict
from tests.unit.company import DEV, ID, KARTHIK, KUMARESAN, MIA, PALANI, RAJ, Legs, now
from tests.unit.test_activity import Sink
from tests.unit.test_jobs import CHAT, START, ZONE, FakeJobs, FakeScheduler
from tests.unit.test_requests import ELI, ERP, MAIL, QUESTION, TEAMS, Company

OFF = dict.fromkeys((ERP, TEAMS, MAIL), Sharing.OFF)
EVERYTHING = dict.fromkeys((ERP, TEAMS, MAIL), Sharing.ALLOW)


class Chain(Company):
    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.legs, self.time, self.told_done = Legs(), now(), []
        self.ends = {}
        self.wire()

    def wire(self):
        """Also what a restart does: everything new but the stored rows."""

        async def tell(asker, root):
            self.told_done.append((asker, root))

        self.chain = RunChain(self.org, self.store, self.legs, self.network, self.bots, tell,
                              now=lambda: self.time)  # fmt: skip
        guard = Orchestrator(self.org, self.store, self.bots, tell, None, self.legs,
                             self.chain.wake)  # fmt: skip
        # The entrance was made with the first one.
        entrance = self.container.orchestrator
        entrance.__dict__.update(guard.__dict__)

    async def look(self, *about, asker=KARTHIK, direct=False, key="job", days=3):
        return await self.chain.look(
            ID[asker], key, QUESTION, [ID[p] for p in about], direct,
            self.ends.setdefault((asker, key), self.time_at(days)),  # a card has one end
        )  # fmt: skip

    def time_at(self, days):
        return now() + timedelta(days=days)

    async def passed(self, *about, **options):
        await self.look(*about, **options)
        await self.settle()
        return await self.look(*about, **options)

    async def settle(self):
        await self.chain.settled()
        await asyncio.gather(*self.container.orchestrator._drafts)
        await asyncio.gather(*self.container.orchestrator._telling)
        await self.chain.settled()

    async def answers(self, person, text="My own words.", send=True):
        (request,) = [r for r in await self.store.waiting(ID[person])]
        await self.container.orchestrator.decide(ID[person], request.id, send, text)
        await self.settle()


@pytest.fixture
def firm(tmp_path):
    return Chain(tmp_path)


def test_a_complete_answer_of_the_lead_never_reaches_the_member(firm):
    async def test():
        result = await firm.passed(ELI)
        assert firm.bots.who == [KUMARESAN] and firm.bots.combined == []
        assert firm.bots.about == [(KUMARESAN, ["Eli Thomas"])]
        assert firm.bots.asked[0][1:3] == ("Karthik V", QUESTION)
        assert result.done and result.answered
        assert result.text == "kumaresan@x.com says: fine.\n(From Kumaresan S's ERP.)"
        assert firm.told_done == [(ID[KARTHIK], request_id_of(ID[KARTHIK], "job"))]

    asyncio.run(test())


MARKED = QUESTION.replace(
    "is the client portal late",
    "[RESOLVED by Kumaresan S's agent] is the client portal late [/RESOLVED]",
)


def test_the_whole_question_goes_on_with_what_is_answered_marked(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- Is the banner approved"}
        firm.bots.settled = {KUMARESAN: ["is the client portal late"]}
        result = await firm.passed(ELI)
        assert [a[0] for a in firm.bots.asked] == [KUMARESAN, ELI]
        asked = firm.bots.asked[1][2]
        assert asked == f"{REST}{MARKED}"
        assert "kumaresan@x.com says" not in asked  # that it is answered, never what was said
        ((question, said),) = firm.bots.combined
        assert question == QUESTION and [name for name, _ in said] == ["Kumaresan S", "Eli Thomas"]
        assert result.text == "SUMMARY of 2" and firm.store.requests == {}

    asyncio.run(test())


def test_nobody_reads_the_words_around_the_marks(firm):
    """The check gets the marked text, and says that all of it is open."""

    async def test():
        firm.bots.gaps = {KUMARESAN: "- Is the banner approved", ELI: f"{REST}{MARKED}"}
        firm.bots.settled = {KUMARESAN: ["is the client portal late"]}
        plain = firm.bots.review

        async def review(question, *rest):
            checked = await plain(question, *rest)
            return replace(checked, open=[question]) if len(checked.open) > 1 else checked

        firm.bots.review = review
        result = await firm.passed(ELI)
        (request,) = await firm.store.waiting(ID[ELI])
        assert request.wanted == MARKED
        await firm.answers(ELI)
        seen = [request.talk, result.steps, *firm.store.exchanges.values()]
        assert "Parts of the message below" not in repr(seen)

    asyncio.run(test())


def test_what_is_not_surely_answered_goes_on_as_it_was_written(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- something the asker never wrote"}
        firm.bots.settled = {KUMARESAN: ["is the client portal late"]}
        await firm.passed(ELI)
        assert [a[2] for a in firm.bots.asked] == [QUESTION, QUESTION]

    asyncio.run(test())


def test_only_what_the_asker_misses_is_asked_along_the_whole_way(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- the date"}
        until, about = firm.time_at(3), [ID[ELI]]
        for _ in range(2):
            await firm.chain.look(ID[KARTHIK], "job", QUESTION, about, False, until, MARKED)
            await firm.settle()
        for *_, question, _ in firm.bots.asked:
            assert question == f"{REST}{MARKED}"
        assert len(firm.bots.asked) == 2
        assert firm.bots.combined[0][0] == f"{REST}{MARKED}"

    asyncio.run(test())


def test_i_cannot_see_it_is_no_answer_and_ends_with_the_person_who_knows(firm):
    """The first real question: the lead saw no tasks and no mail, and the member's mail failed."""

    async def test():
        tasks, mail = "which tasks Eli has", "who sent the invoice mail"
        firm.store.choices[ID[ELI]] = EVERYTHING  # nothing here is on "Ask me"
        firm.bots.gaps = {KUMARESAN: f"- {tasks}\n- {mail}", ELI: f"- {mail}"}
        firm.bots.empty = {KUMARESAN}
        firm.bots.failed = {ELI: ["gmail"]}
        firm.bots.broken = {ELI: ["Reconnect your Gmail."]}
        result = await firm.passed(ELI)
        assert firm.bots.reviewed == [(KUMARESAN, False), (ELI, True)]  # whose own work it is
        assert not result.done and result.waiting_for == ["Eli Thomas"]
        assert "kumaresan" not in result.text  # nothing was found there, so nothing is said
        assert firm.bots.asked[1][2] == QUESTION
        (request,) = await firm.store.waiting(ID[ELI])
        assert (request.wanted, request.status) == ("", "pending")
        assert request.draft == "eli@x.com says: fine."  # what was found waits there too
        assert "eli@x.com" not in repr(await firm.look(ELI))
        assert len(firm.bots.asked) == 2  # what is always shared is not searched a second time
        (opening,) = request.talk
        assert "Reconnect your Gmail.\n\nStill open:\n- who sent" in opening.text
        await firm.answers(ELI, "Microsoft sent it.")
        result = await firm.look(ELI)
        assert result.done and "Microsoft sent it." in result.text
        assert "kumaresan" not in result.text and "No answer" not in result.text
        kept = repr([e for (who, _), e in firm.store.exchanges.items() if who == ID[ELI]])
        assert "Mail could not be read." in kept and "Reconnect" not in kept

    asyncio.run(test())


def test_the_owner_sees_what_was_found_even_if_it_answers_nothing(firm):
    """As it happened: everything was on "Always share", and the card only said "Can you help"."""

    async def test():
        firm.store.choices[ID[ELI]] = EVERYTHING
        firm.bots.gaps = {KUMARESAN: "- all", ELI: "- all"}
        firm.bots.empty = {KUMARESAN, ELI}
        result = await firm.passed(ELI)
        (request,) = await firm.store.waiting(ID[ELI])
        assert request.draft == "" and request.topics == [RequestType.QUESTION]
        (opening,) = request.talk
        assert opening.text.startswith("I looked in your ERP and Teams and mail. I found nothing")
        assert "What I saw:\neli@x.com says: fine." in opening.text
        assert "eli@x.com" not in result.text  # that stays with the owner
        assert [a[0] for a in firm.bots.asked] == [KUMARESAN, ELI]  # not searched twice
        # After a restart that is no longer known, so the assistant looks once more.
        firm.store.requests[request.id] = replace(request, status="drafting", talk=[])
        await firm.container.orchestrator.resume()
        await firm.settle()
        assert firm.bots.asked[-1][3] == {"erp", "teams", "gmail"} and len(firm.bots.asked) == 3
        assert "What I saw:" in firm.store.requests[request.id].talk[0].text

    asyncio.run(test())


def test_an_assistant_that_failed_says_so_and_does_not_try_again_by_itself(firm):
    async def test():
        firm.store.choices[ID[ELI]] = EVERYTHING
        firm.bots.gaps = {KUMARESAN: "- all"}
        firm.bots.fails = {ELI: [ConnectionError("away")]}
        await firm.passed(ELI)
        (request,) = await firm.store.waiting(ID[ELI])
        assert "I could not finish looking. Press “Generate new answer”" in request.talk[0].text
        assert len(firm.bots.asked) == 2

    asyncio.run(test())


@pytest.mark.parametrize("connected", [set(), {"erp"}])
def test_where_nobody_is_below_the_user_is_asked_even_without_a_source(firm, connected):
    async def test():
        firm.bots.sources[ELI] = connected
        firm.bots.gaps = {KUMARESAN: "- all", ELI: "- all"}
        result = await firm.passed(ELI)
        assert result.waiting_for == ["Eli Thomas"]
        (request,) = await firm.store.waiting(ID[ELI])
        assert request.topics == [RequestType.QUESTION]
        assert "Tell me what you know" in request.talk[0].text

    asyncio.run(test())


def test_who_shares_nothing_is_not_asked_either(firm):
    async def test():
        firm.store.choices[ID[ELI]] = OFF
        firm.bots.gaps = {KUMARESAN: "- all"}
        result = await firm.passed(ELI)
        assert result.done and "- Eli Thomas: does not share this" in result.text
        assert firm.store.requests == {}

    asyncio.run(test())


def test_declining_also_keeps_back_what_was_found(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- all", ELI: "- who sent the mail"}
        await firm.passed(ELI)
        await firm.answers(ELI, send=False)
        result = await firm.look(ELI)
        assert result.done and result.text.endswith("- Eli Thomas: declined to answer")
        assert "eli@x.com" not in result.text  # nor what was found before they declined

    asyncio.run(test())


@pytest.mark.parametrize("trouble", ["check", "summary", "lead", "off"])
def test_a_failure_on_the_way_does_not_stop_it(firm, trouble):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- all"}
        if trouble == "check":
            firm.bots.gaps = {KUMARESAN: ConnectionError("away")}
        if trouble == "summary":
            firm.bots.no_summary = True
        if trouble == "lead":
            firm.bots.fails = {KUMARESAN: [ConnectionError("away")]}
        if trouble == "off":
            firm.store.choices[ID[KUMARESAN]] = OFF
        result = await firm.passed(ELI)
        assert result.done and result.answered and ELI in firm.bots.who
        if trouble == "summary":
            assert "**Kumaresan S**: kumaresan@x.com says" in result.text
            assert "**Eli Thomas**: eli@x.com says" in result.text
        if trouble in ("lead", "off"):
            assert result.text == "eli@x.com says: fine.\n(From Eli Thomas's ERP.)"

    asyncio.run(test())


def test_an_uncertain_answer_waits_for_the_user_of_the_last_bot(firm):
    async def test():
        firm.bots.gaps, firm.bots.doubts = {KUMARESAN: "- all"}, {ELI: ["the date"]}
        result = await firm.passed(ELI)
        assert result.waiting_for == ["Eli Thomas"] and "eli@x.com" not in repr(result)
        assert told(result.steps)[-2:] == ["Eli looked task_status unsure", "Eli put Eli"]
        (request,) = await firm.store.waiting(ID[ELI])
        assert request.question == QUESTION and request.wanted == ""
        assert "Still open:\n- the date (not certain)" in request.talk[0].text
        # Teams and mail are on "Ask me", so what they hold is added to what was found.
        assert request.draft == "eli@x.com says: fine.\n\neli@x.com says: fine."
        assert firm.bots.asked[-1][3] == {"teams", "gmail"}

    asyncio.run(test())


@pytest.mark.parametrize("looked", [[], ["gmail"]])
def test_an_answer_that_nothing_was_read_for_is_not_certain(firm, looked):
    async def test():
        # Mail is on "Ask me", so at once it cannot have looked there.
        firm.bots.gaps, firm.bots.looked = {KUMARESAN: "- all"}, {ELI: looked}
        assert (await firm.passed(ELI)).waiting_for == ["Eli Thomas"]

    asyncio.run(test())


def test_an_uncertain_lead_gives_nothing_and_passes_all_of_it_on(firm):
    async def test():
        firm.bots.doubts = {KUMARESAN: ["the date"]}
        result = await firm.passed(ELI)
        assert result.text == "eli@x.com says: fine.\n(From Eli Thomas's ERP.)"
        assert firm.bots.asked[1][2] == QUESTION
        assert await firm.store.waiting(ID[KUMARESAN]) == []

    asyncio.run(test())


class Teams:
    """A question to whole teams. The people are as `AskPeople` takes them from the chart."""

    def __init__(self, firm, *about, asker=KARTHIK):
        self.firm, self.about, self.asker = firm, [ID[p] for p in about], asker

    async def look(self):
        return await self.firm.chain.look(
            ID[self.asker], "job", QUESTION, self.about, False, self.firm.time_at(3), team=True
        )

    async def passed(self):
        await self.look()
        await self.firm.settle()
        return await self.look()


def test_a_team_is_asked_whole_even_if_the_lead_knows_everything(firm):
    async def test():
        result = await Teams(firm, KUMARESAN, ELI, DEV).passed()
        assert sorted(a[0] for a in firm.bots.asked) == sorted([KUMARESAN, ELI, DEV])  # once each
        assert all(about == [] for _, about in firm.bots.about)  # each about their own work
        assert all(own for _, own in firm.bots.reviewed)
        assert all(q.startswith(QUESTION) and "own part" in q for _, _, q, _ in firm.bots.asked)
        askers = {who: asker for who, asker, *_ in firm.bots.asked}
        assert askers[KUMARESAN] == "Karthik V"
        ((question, said),) = firm.bots.combined  # one report, by the lead's bot
        assert question == QUESTION
        assert {n for n, _ in said} == {"Kumaresan S", "Eli Thomas", "Dev Thomas"}
        assert result.done and result.text == "SUMMARY of 3"
        assert firm.store.requests == {}

    asyncio.run(test())


def test_all_teams_give_one_report_each_with_whose_it_is(firm):
    async def test():
        result = await Teams(firm, PALANI, MIA, RAJ, KUMARESAN, ELI, DEV).passed()
        assert len(firm.bots.asked) == 6 and len(firm.bots.combined) == 2
        assert result.text == (
            "**Report of Palani M’s team**\n\nSUMMARY of 3\n\n"
            "**Report of Kumaresan S’s team**\n\nSUMMARY of 3"
        )

    asyncio.run(test())


def test_the_report_waits_for_a_lead_who_has_to_answer_themselves(firm):
    async def test():
        firm.bots.doubts = {KUMARESAN: ["the date"]}
        teams = Teams(firm, KUMARESAN, ELI, DEV)
        result = await teams.passed()
        assert result.waiting_for == ["Kumaresan S"] and firm.bots.combined == []
        assert "eli@x.com says" in result.text and "kumaresan@x.com" not in result.text
        (request,) = await firm.store.waiting(ID[KUMARESAN])
        assert (request.requester, request.origin) == (ID[KARTHIK], "")
        await firm.settle()
        firm.wire()  # a restart
        await firm.answers(KUMARESAN, "On Friday.")
        result = await teams.look()
        assert result.done and result.text == "SUMMARY of 3" and len(firm.bots.combined) == 1
        assert dict(firm.bots.combined[0][1])["Kumaresan S"].startswith("On Friday.")

    asyncio.run(test())


def test_whoever_of_a_team_gives_nothing_is_named_and_the_others_still_count(firm):
    async def test():
        firm.store.choices[ID[KUMARESAN]] = firm.store.choices[ID[ELI]] = OFF
        result = await Teams(firm, KUMARESAN, ELI, DEV).passed()
        assert result.done and result.text.startswith("dev@x.com says: fine.")
        assert "- Kumaresan S: does not share this" in result.text
        assert "- Eli Thomas: does not share this" in result.text

    asyncio.run(test())


def test_someone_only_in_between_is_not_asked_themselves(firm):
    async def test():
        boss = MIA  # becomes the one above Karthik
        firm.org.put(boss, "ceo")
        firm.org.put(KARTHIK, "pm", boss)
        result = await Teams(firm, KUMARESAN, ELI, DEV, asker=boss).passed()
        assert KARTHIK not in firm.bots.who and len(firm.bots.asked) == 3
        assert result.done and result.text == "SUMMARY of 3"

    asyncio.run(test())


def test_what_a_lead_sees_of_a_question_to_their_team(firm):
    async def test():
        result = await Teams(firm, KUMARESAN, ELI, DEV).passed()
        assert told(result.steps) == [
            "you passed Kumaresan",
            "Kumaresan looked task_status all", "Kumaresan returned Kumaresan",  # for the report
            "Kumaresan passed Eli", "Eli looked task_status all", "Eli returned Kumaresan",
            "Kumaresan passed Dev", "Dev looked task_status all", "Dev returned Kumaresan",
            "Kumaresan summed you",
        ]  # fmt: skip
        assert [s.depth for s in result.steps] == [0, 1, 1, 1, 2, 2, 1, 2, 2, 1]
        kept = [e for (who, _), e in firm.store.exchanges.items() if who == ID[KUMARESAN]]
        (whole,) = [e for e in kept if e.note.startswith("Asked about")]
        assert whole.note == "Asked about Eli Thomas, Dev Thomas."

    asyncio.run(test())


def test_waiting_for_a_turn_at_the_ai_is_not_being_slow(firm, monkeypatch):
    """As it happened: four assistants shared the free plan, and all were stopped at 2 minutes."""

    async def test():
        monkeypatch.setattr(orchestrator, "ANSWER_TIME", timedelta(seconds=0.2))

        async def turn():
            with waiting():
                await asyncio.sleep(0.4)

        async def slow():
            await asyncio.sleep(0.4)

        firm.bots.fails = {ELI: [turn], KUMARESAN: [turn], DEV: [slow]}
        result = await Teams(firm, KUMARESAN, ELI, DEV).passed()
        assert result.waiting_for == ["Dev Thomas"]  # who really was too slow
        assert "eli@x.com says" in result.text and "kumaresan@x.com says" in result.text

    asyncio.run(test())


def test_the_teams_are_told_one_after_the_other(firm):
    async def test():
        result = await Teams(firm, KUMARESAN, ELI, DEV, PALANI, MIA, RAJ).passed()
        names = [s.name for s in result.steps if s.depth]
        first = {"Kumaresan S", "Eli Thomas", "Dev Thomas"}
        half = len(names) // 2
        assert set(names[:half]) == first and not set(names[half:]) & first

    asyncio.run(test())


def test_the_page_cannot_skip_the_lead_of_a_team(firm, tmp_path):
    async def test():
        jobs = FakeJobs(SimpleNamespace(now=now))
        people = [Target("Kumaresan S", ID[KUMARESAN], []), Target("Eli", ID[ELI], ["Kumaresan S"])]
        way = Way(QUESTION, people, firm.time_at(3), team=True)
        (job,) = await jobs.add([Job("Ask", way)], CHAT)
        manage = ManageJobs(jobs, FakeScheduler(), now)
        assert not (await manage.confirm(job.id, direct=True)).details.direct

    asyncio.run(test())


SHUT = "This could not be checked, because Teams is not shared:\n- the chat"


@pytest.mark.parametrize("facts", [True, False])
def test_what_is_never_shared_is_said_at_once_without_a_card(firm, facts):
    async def test():
        firm.store.choices[ID[ELI]] = {TEAMS: Sharing.OFF}
        firm.bots.gaps = {KUMARESAN: "- all"}
        firm.bots.empty = {KUMARESAN} | (set() if facts else {ELI})
        firm.bots.only_closed = {ELI: ["the chat"]}
        result = await firm.passed(ELI)
        found = "eli@x.com says: fine.\n\n" if facts else ""
        source = "\n(From Eli Thomas's ERP.)" if facts else ""
        assert result.done and result.text == f"{found}{SHUT}{source}"
        assert firm.store.requests == {} and firm.bots.closed == [[], ["Teams"]]
        assert all("teams" not in sources for *_, sources in firm.bots.asked)

    asyncio.run(test())


def test_what_is_never_shared_goes_back_with_the_rest_of_the_card(firm):
    async def test():
        firm.store.choices[ID[ELI]] = {TEAMS: Sharing.OFF, MAIL: Sharing.ALLOW}
        firm.bots.gaps = {KUMARESAN: "- all", ELI: "- the mail"}
        firm.bots.only_closed = {ELI: ["the chat"]}
        await firm.passed(ELI)
        (request,) = await firm.store.waiting(ID[ELI])
        assert "Still open:\n- the mail" in request.talk[0].text
        assert request.draft == f"eli@x.com says: fine.\n\n{SHUT}"
        await firm.container.orchestrator.redraft(ID[ELI], request.id)
        await firm.settle()
        (request,) = await firm.store.waiting(ID[ELI])
        assert request.draft == f"eli@x.com says: fine.\n\n{SHUT}"  # all of it once more
        assert firm.bots.asked[-1][2] == QUESTION

    asyncio.run(test())


def test_a_failed_first_look_keeps_what_was_found(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- all", ELI: "- the mail"}
        firm.bots.fails = {ELI: [None, ConnectionError("away"), ConnectionError("away")]}
        await firm.passed(ELI)
        for _ in range(2):
            (request,) = await firm.store.waiting(ID[ELI])
            assert request.draft == "eli@x.com says: fine." and "Try again" in request.note
            await firm.container.orchestrator.redraft(ID[ELI], request.id)
            await firm.settle()

    asyncio.run(test())


def test_a_card_made_right_before_a_restart_is_not_made_again(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- all", ELI: "- all"}
        await firm.passed(ELI)
        asked = len(firm.bots.asked)
        firm.legs.rows = {k: replace(leg, status="new") if leg.owner == ID[ELI] else leg
                          for k, leg in firm.legs.rows.items()}  # fmt: skip
        result = await firm.passed(ELI)
        assert result.waiting_for == ["Eli Thomas"] and len(firm.bots.asked) == asked
        assert len(firm.store.requests) == 1

    asyncio.run(test())


def test_the_member_sees_who_began_it_and_decides(firm):
    async def test():
        firm.bots.gaps = dict.fromkeys((KUMARESAN, ELI), "- is the banner approved")
        firm.bots.settled = {KUMARESAN: ["is the client portal late"]}
        result = await firm.passed(ELI)
        assert not result.done and result.waiting_for == ["Eli Thomas"]
        assert "kumaresan@x.com says" in result.text  # what is known already
        (request,) = await firm.store.waiting(ID[ELI])
        assert (request.requester, request.origin) == (ID[KUMARESAN], ID[KARTHIK])
        assert (request.question, request.wanted) == (QUESTION, MARKED)
        assert set(request.topics) == {TEAMS, MAIL, RequestType.QUESTION}
        await firm.answers(ELI)
        result = await firm.look(ELI)
        assert result.done and result.text == "SUMMARY of 2"
        said = dict(firm.bots.combined[0][1])["Eli Thomas"]
        assert said == "My own words.\n(Sent by Eli Thomas.)"
        # The lead can read what went through them.
        kept = [e for (owner, _), e in firm.store.exchanges.items() if owner == ID[KUMARESAN]]
        assert len(kept) == 1 and "My own words." in kept[0].answer

    asyncio.run(test())


def test_someone_who_declines_is_named(firm):
    async def test():
        firm.store.choices[ID[KUMARESAN]] = OFF
        firm.store.choices[ID[ELI]] = {ERP: Sharing.OFF}
        await firm.passed(ELI)
        await firm.answers(ELI, send=False)
        result = await firm.look(ELI)
        assert result.done and not result.answered
        assert "- Eli Thomas: declined to answer" in result.text

    asyncio.run(test())


def test_the_cards_close_with_the_question(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- mail", ELI: "- mail"}
        await firm.passed(ELI)
        (request,) = await firm.store.waiting(ID[ELI])
        root = await firm.legs.get(request_id_of(ID[KARTHIK], "job"))
        assert request.expires_at == root.expires_at
        firm.time = root.expires_at
        result = await firm.passed(ELI)
        assert result.done and await firm.store.waiting(ID[ELI]) == []
        assert result.text.startswith("kumaresan@x.com says")  # what was given by then
        assert "- Eli Thomas: did not answer in time" in result.text and "eli@" not in result.text

    asyncio.run(test())


def test_two_teams_give_two_reports(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- all", PALANI: "- all"}
        firm.bots.fails = {MIA: [ConnectionError("away")]}
        firm.store.choices[ID[MIA]] = {TEAMS: Sharing.OFF, MAIL: Sharing.OFF}
        result = await firm.passed(ELI, RAJ, MIA)
        assert result.waiting_for == ["Mia Rao"]  # her bot failed, so she is asked herself
        await firm.answers(MIA, send=False)
        result = await firm.look(ELI, RAJ, MIA)
        assert len(firm.bots.combined) == 2
        assert sorted(len(said) for _, said in firm.bots.combined) == [2, 2]
        assert result.text.count("SUMMARY") == 2
        assert "- Mia Rao: declined to answer" in result.text
        for _, _, question, _ in firm.bots.asked:  # nobody sees another's answer
            assert "says" not in question

    asyncio.run(test())


def test_every_level_has_a_report_from_everyones_own_words(firm):
    """Four levels. A report never comes from another report, so that no mistake adds up."""

    async def test():
        firm.org.put(KARTHIK, "spm")
        firm.org.put(RAJ, "ceo")
        firm.org.put(PALANI, "pm", KARTHIK)
        firm.org.put(KUMARESAN, "tl", PALANI)
        firm.org.put(KARTHIK, "spm", RAJ)
        firm.bots.gaps = {p: "- all" for p in (KARTHIK, PALANI, KUMARESAN)}
        result = await firm.passed(ELI, asker=RAJ)
        assert [a[0] for a in firm.bots.asked] == [KARTHIK, PALANI, KUMARESAN, ELI]
        assert [len(said) for _, said in firm.bots.combined] == [2, 3, 4]  # from the bottom up
        said = firm.bots.combined[-1][1]
        assert [name for name, _ in said] == ["Karthik V", "Palani M", "Kumaresan S", "Eli Thomas"]
        assert said[3][1] == "eli@x.com says: fine.\n(From Eli Thomas's ERP.)"
        assert result.text == "SUMMARY of 4"
        assert all(question.endswith(QUESTION) for _, _, question, _ in firm.bots.asked)
        page = shown(result.steps)
        reports = [(s["name"], s["text"]) for s in page if s["kind"] == "summed"]
        assert reports == [
            ("Kumaresan S", "SUMMARY of 2"),
            ("Palani M", "SUMMARY of 3"),
            ("Karthik V", "SUMMARY of 4"),
        ]  # fmt: skip
        own = [s["name"] for s in page if s["kind"] == "looked" and s["text"]]
        assert own == ["Karthik V", "Palani M", "Kumaresan S"]  # what they had to say themselves

    asyncio.run(test())


def test_a_lead_with_only_one_team_below_has_the_same_report(firm):
    """The same answers again would only cost another AI call."""

    async def test():
        firm.org.put(KARTHIK, "spm")
        firm.org.put(RAJ, "ceo")
        firm.org.put(KARTHIK, "spm", RAJ)
        result = await Teams(firm, ELI, DEV, asker=RAJ).passed()
        assert result.text == "SUMMARY of 2" and len(firm.bots.combined) == 1
        reports = [s.name for s in result.steps if s.kind == "summed"]
        assert reports == ["Kumaresan S", "Karthik V"]

    asyncio.run(test())


def test_waiting_leads_leave_room_for_their_teams(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- all", PALANI: "- all"}
        for n in range(MAX_WORKING + 3):
            await firm.look(ELI, RAJ, key=f"job-{n}")
        async with asyncio.timeout(20):
            await firm.settle()
        for n in range(MAX_WORKING + 3):
            assert (await firm.look(ELI, RAJ, key=f"job-{n}")).done

    asyncio.run(test())


def test_after_a_restart_nobody_is_asked_twice(firm):
    async def test():
        async def hangs():
            await asyncio.sleep(60)

        firm.bots.gaps = {KUMARESAN: "- all"}
        firm.bots.fails = {ELI: [hangs]}
        await firm.look(ELI)
        while ELI not in firm.bots.who:
            await asyncio.sleep(0.01)
        await firm.chain.close()  # the app stops
        firm.wire()
        result = await firm.passed(ELI)
        assert [a[0] for a in firm.bots.asked] == [KUMARESAN, ELI, ELI]
        assert result.text == "SUMMARY of 2"

    asyncio.run(test())


def test_a_step_is_not_paid_for_again_and_again(firm):
    async def test():
        await firm.look(ELI)
        await firm.settle()
        firm.legs.rows = {k: replace(leg, status="new", attempts=2, answer="")
                          if leg.owner == ID[KUMARESAN] else replace(leg, status="passed")
                          for k, leg in firm.legs.rows.items()}  # fmt: skip
        firm.bots.asked.clear()
        await firm.passed(ELI)
        assert firm.bots.who == [ELI]  # the lead's bot had its two attempts

    asyncio.run(test())


def test_cancelling_reaches_every_level(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- mail", ELI: "- mail"}
        await firm.passed(ELI)
        await firm.chain.withdraw(ID[KARTHIK], "job")
        assert await firm.store.waiting(ID[ELI]) == [] and firm.legs.rows == {}

    asyncio.run(test())


def test_someone_who_moves_meanwhile_is_named(firm):
    async def test():
        async def moves():
            firm.org.put(ELI, "employee", PALANI)

        firm.bots.fails = {KUMARESAN: [moves]}
        firm.bots.gaps = {KUMARESAN: "- all"}
        result = await firm.passed(ELI)
        assert ELI not in firm.bots.who
        assert "- Eli Thomas: could not be reached on the team chart" in result.text

    asyncio.run(test())


# Directly


def test_directly_skips_the_lead_who_learns_only_that_it_happened(firm):
    async def test():
        result = await firm.passed(ELI, direct=True)
        assert firm.bots.who == [ELI] and firm.bots.asked[0][1] == "Karthik V"
        assert "eli@x.com says" in result.text and firm.bots.combined == []
        ((owner, _), note), *_ = [
            item for item in firm.store.exchanges.items() if item[0][0] == ID[KUMARESAN]
        ]
        assert note.note == "Karthik V asked Eli Thomas directly."
        assert (note.question, note.answer) == ("", "")
        assert (ID[KARTHIK], ID[KUMARESAN], note.id, "question", "direct") in firm.store.log

    asyncio.run(test())


def test_directly_still_waits_for_the_persons_own_choice(firm):
    async def test():
        firm.store.choices[ID[ELI]] = {ERP: Sharing.OFF}
        result = await firm.passed(ELI, direct=True)
        assert not result.done and result.waiting_for == ["Eli Thomas"]
        (request,) = await firm.store.waiting(ID[ELI])
        assert (request.requester, request.origin) == (ID[KARTHIK], "")

    asyncio.run(test())


@pytest.mark.parametrize(("asker", "target"), [(KUMARESAN, ELI), (PALANI, ELI), (ELI, KARTHIK)])
def test_who_may_not_skip_anyone_is_refused(firm, asker, target):
    with pytest.raises(DomainError, match="cannot ask them directly"):
        asyncio.run(firm.look(target, asker=asker, direct=True))
    assert firm.bots.asked == [] and firm.legs.rows == {}


# The door


def test_the_door_takes_only_the_next_step_or_a_stored_one(firm):
    async def test():
        ask, eli = firm.network.ask, firm.store.bot(ELI)
        assert (await ask(ID[KARTHIK], eli, QUESTION)).state == "refused"  # skips a step
        assert (await ask(ID[KARTHIK], eli, QUESTION, "no such step")).state == "refused"
        firm.store.choices[ID[ELI]] = {ERP: Sharing.OFF}
        await firm.passed(ELI, direct=True)
        (leg,) = [leg for leg in firm.legs.rows.values() if leg.owner == ID[ELI]]
        firm.bots.asked.clear()
        for other in (PALANI, MIA, KUMARESAN):  # someone else's step
            assert (await ask(ID[other], eli, QUESTION, leg.id)).state == "refused"
        firm.org.put(ELI, "employee", "")
        assert (await ask(ID[KARTHIK], eli, QUESTION, leg.id)).state == "refused"  # has moved
        assert firm.bots.asked == []

    asyncio.run(test())


def test_a_step_that_is_over_opens_nothing(firm):
    async def test():
        await firm.passed(ELI, direct=True)
        (leg,) = [leg for leg in firm.legs.rows.values() if leg.owner == ID[ELI]]
        assert leg.status == "done"
        again = await firm.network.ask(ID[KARTHIK], firm.store.bot(ELI), QUESTION, leg.id)
        assert again.state == "refused"

    asyncio.run(test())


def test_the_lead_is_not_asked_for_their_own_sources(firm):
    """Their "Ask me" sources stay closed, and no card reaches them."""

    async def test():
        firm.bots.gaps = {KUMARESAN: "- all"}
        await firm.passed(ELI)
        assert firm.bots.asked[0][3] == {"erp"}
        assert await firm.store.waiting(ID[KUMARESAN]) == []
        assert RequestType.QUESTION not in firm.store.choices

    asyncio.run(test())


# The follow-up that waits for it


class Clock:
    now = START


class Chats:
    def __init__(self):
        self.said = []

    async def append(self, chat, messages):
        self.said += [m.content for m in messages]
        self.sources = [s for m in messages for s in m.sources]


class Scheduler:
    def require_ready(self):
        pass

    async def start(self, job):
        pass

    async def cancel(self, job):
        pass


async def follow(firm, direct=False):
    """A job as the chat prepares it, started by the click."""
    clock, chats = Clock(), Chats()
    store, people = FakeJobs(clock), firm.asks(KARTHIK)
    people._chain = firm.chain
    way = Way(QUESTION, [Target("Eli Thomas", ID[ELI], ["Kumaresan S"])], firm.time_at(3))
    (job,) = await store.add([Job("Ask about Eli Thomas", way)], CHAT)
    manage = ManageJobs(store, Scheduler(), now, people.withdraw)
    assert (await manage.confirm(job.id, direct=direct)).details.direct is direct
    jobs = RunJobs(store, None, None, None, None, chats, ZONE, None, people.withdraw,
                   pass_on=people.pass_on)  # fmt: skip

    async def step(moment=None, settle=True):
        after = await jobs.step(job.id, moment or now())
        if settle:
            await firm.settle()
        return after, store.kept[job.id]

    return step, chats, manage, job.id


def test_the_result_comes_to_the_chat_and_says_who_can_see_it(firm):
    async def test():
        step, chats, *_ = await follow(firm)
        after, job = await step()
        assert after and job.progress == "Being asked"
        after, job = await step()
        assert (after, job.status) == (None, "done")
        assert job.result.endswith(
            "Asked through Kumaresan S, who can see the question and the answer."
        )
        assert "kumaresan@x.com says" in chats.said[0] and firm.legs.rows == {}
        assert [(s.kind, s.detail) for s in chats.sources] == [("timeline", job.id)]

    asyncio.run(test())


def test_what_is_known_is_shown_while_someone_still_decides(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- mail", ELI: "- mail"}
        step, chats, *_ = await follow(firm)
        await step()
        _, job = await step()
        assert (job.status, job.progress) == ("running", "Waiting for Eli Thomas to answer")
        assert "kumaresan@x.com says" in job.result and chats.said == []
        await firm.answers(ELI)
        _, job = await step()
        assert job.status == "done" and "SUMMARY of 2" in job.result

    asyncio.run(test())


def test_directly_from_the_card_and_stopping_it(firm):
    async def test():
        firm.store.choices[ID[ELI]] = {ERP: Sharing.OFF}
        step, _, manage, job_id = await follow(firm, direct=True)
        await step()
        assert len(await firm.store.waiting(ID[ELI])) == 1
        assert (await manage.cancel(job_id)).status == "cancelled"
        assert await firm.store.waiting(ID[ELI]) == [] and firm.legs.rows == {}

    asyncio.run(test())


def test_only_a_no_ends_it_and_not_a_database_that_is_away(firm):
    async def test():
        step, *_ = await follow(firm, direct=True)
        tree = firm.legs.tree

        async def away(root):
            raise DomainError("The database is away.")

        firm.legs.tree = away
        after, job = await step()
        assert after and job.status == "running"
        firm.legs.tree = tree
        firm.org.put(ELI, "employee", PALANI)
        firm.org.put(PALANI, "tl", "")  # no longer below the asker
        after, job = await step()
        assert (after, job.status) == (None, "failed") and "directly" in job.result

    asyncio.run(test())


def test_the_page_names_both_the_asker_and_who_passed_it_on(firm):
    async def test():
        firm.store.choices[ID[KUMARESAN]] = OFF
        firm.store.choices[ID[ELI]] = {ERP: Sharing.OFF}
        await firm.passed(ELI)

    asyncio.run(test())
    page = firm.browser(ELI).get("/api/requests").json()
    (item,) = page["pending"]
    assert (item["from"], item["through"]) == ("Karthik V", "Kumaresan S")
    assert {(r["requester"], r["through"]) for r in page["log"]} == {("Karthik V", "Kumaresan S")}


def test_the_record_points_back_to_the_question_and_holds_no_text(firm):
    async def test():
        sink = Sink()
        tracer = Tracer(sink)
        firm.chain._tracer = firm.container.orchestrator._tracer = tracer
        firm.bots.gaps = {KUMARESAN: "- all"}
        with tracer.of(ID[KARTHIK]).trace("question", "chat"):
            began = tracing.current()
            await firm.look(ELI)
        await firm.settle()
        (trace, steps), = [t for t in sink.traces if t[0].kind == "chain"]
        assert (trace.cause, trace.user_id) == (began, ID[KARTHIK])
        assert [s.user_id for s in steps if s.kind == "colleague"] == [ID[KUMARESAN], ID[ELI]]
        assert "banner" not in repr(sink.traces) and "says" not in repr(sink.traces)

    asyncio.run(test())


def test_being_told_ends_the_follow_up_and_clears_the_question(firm):
    """As in the app: whoever is told picks the result up at once, which clears everything."""

    async def test():
        step, chats, *_ = await follow(firm)

        async def tell(asker, root):
            await step(settle=False)

        firm.chain._tell_asker = tell
        async with asyncio.timeout(10):
            await step()
            await firm.settle()
        assert len(chats.said) == 1 and firm.legs.rows == {}
        assert not firm.chain._running and not firm.chain._telling

    asyncio.run(test())


# What everyone on the way can see


def told(steps):
    """Each step as the page gets it, in short: who, what, to whom."""
    you = lambda name, mine: "you" if mine else name.split()[0]  # noqa: E731
    return [
        " ".join(filter(None, [you(s["name"], s["mine"]), s["kind"], *s["places"], s["found"],
                               you(s["to"], s["to_me"]) if s["to"] else ""]))
        for s in shown(steps)
    ]  # fmt: skip


def seen_by(firm, person):
    return [told(e.steps) for (who, _), e in firm.store.exchanges.items() if who == ID[person]]


def test_everyone_sees_the_same_way_from_their_own_place(firm):
    """The Odoo question: the lead's ERP held nothing, and the member's mail answered it."""

    async def test():
        firm.store.choices = {ID[KUMARESAN]: EVERYTHING, ID[ELI]: EVERYTHING}
        firm.bots.gaps, firm.bots.empty = {KUMARESAN: "- was the account made"}, {KUMARESAN}
        firm.bots.looked = {KUMARESAN: ["erp"], ELI: ["gmail"]}
        result = await firm.passed(ELI)
        assert told(result.steps) == [
            "you passed Kumaresan",
            "Kumaresan looked task_status none",
            "Kumaresan passed Eli",
            "Eli looked mail_summary all",
            "Eli returned Kumaresan",
            "Kumaresan forwarded you",
        ]
        assert seen_by(firm, KUMARESAN) == [[
            "you received Karthik",
            "you looked task_status none",
            "you passed Eli",
            "Eli looked mail_summary all",
            "Eli returned you",
            "you forwarded Karthik",
        ]]  # fmt: skip
        assert seen_by(firm, ELI) == [[
            "you received Kumaresan", "you looked mail_summary all", "you returned Kumaresan",
        ]]  # fmt: skip
        # The page draws the lines between people from these.
        assert [(s["ref"], s["to_ref"]) for s in shown(result.steps) if s["kind"] == "passed"] == [
            (ref(ID[KARTHIK]), ref(ID[KUMARESAN])), (ref(ID[KUMARESAN]), ref(ID[ELI])),
        ]  # fmt: skip
        assert result.steps[2].text == "- was the account made"
        # Named and logged is only what was opened, not all that is shared.
        assert result.steps[4].text == result.text
        assert result.text == "eli@x.com says: fine.\n(From Eli Thomas's mail.)"
        assert [r for _, who, _, r, _ in firm.store.log if who == ID[ELI]] == [MAIL]

    asyncio.run(test())


def test_the_way_shows_the_card_the_owners_answer_and_the_summary(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- mail", ELI: "- mail"}
        waiting = await firm.passed(ELI)
        assert told(waiting.steps)[-2:] == ["Eli looked task_status part", "Eli put Eli"]
        assert seen_by(firm, KUMARESAN)[0][-1] == "Eli put Eli"  # also while it is going on
        await firm.answers(ELI)
        done = await firm.look(ELI)
        assert told(done.steps)[-2:] == ["Eli sent Kumaresan", "Kumaresan summed you"]
        assert done.steps[-1].text == "SUMMARY of 2"
        (card,) = seen_by(firm, ELI)
        assert card[-1] == "you sent Kumaresan"
        assert "SUMMARY" not in repr([e for (who, _), e in firm.store.exchanges.items()
                                      if who == ID[ELI]])  # fmt: skip

    asyncio.run(test())


@pytest.mark.parametrize("how", ["declined", "expired", "withdrawn"])
def test_the_way_says_how_it_ended(firm, how):
    async def test():
        firm.bots.gaps = firm.bots.gaps | {KUMARESAN: "- all", ELI: "- all"}
        firm.bots.empty = {KUMARESAN, ELI}
        await firm.passed(ELI)
        if how == "declined":
            await firm.answers(ELI, send=False)
        if how == "expired":
            firm.time = firm.time_at(4)
            await firm.look(ELI)
            await firm.settle()
        if how == "withdrawn":
            await firm.chain.withdraw(ID[KARTHIK], "job")
            assert seen_by(firm, KUMARESAN)[0][-1] == "you withdrawn"
            return
        way = told((await firm.look(ELI)).steps)
        assert way[-2:] == [f"Eli {how}", "Kumaresan failed"]

    asyncio.run(test())


def test_two_members_each_have_their_steps_between_the_leads(firm):
    async def test():
        firm.bots.gaps = {PALANI: "- all"}
        way = told((await firm.passed(MIA, RAJ)).steps)
        assert way[0] == "you passed Palani" and way[-1] == "Palani summed you"
        assert {"Mia returned Palani", "Raj returned Palani"} <= set(way[4:-1])

    asyncio.run(test())


def test_a_way_that_cannot_be_shown_stops_nothing(firm):
    async def test():
        async def away(*_):
            raise DomainError("The database is away.")

        firm.store.save_steps = away
        firm.bots.gaps = {KUMARESAN: "- all"}
        assert (await firm.passed(ELI)).answered

    asyncio.run(test())


def test_the_follow_up_keeps_the_way_and_the_page_gets_no_ids(firm):
    async def test():
        step, *_ = await follow(firm)
        await step()
        _, job = await step()
        assert job.status == "done" and firm.legs.rows == {}
        page = as_dict(job)["steps"]
        assert [s["kind"] for s in page] == ["passed", "looked", "returned"]
        assert page[-1]["to_me"] and not any(i in repr(page) for i in ID.values())

    asyncio.run(test())
