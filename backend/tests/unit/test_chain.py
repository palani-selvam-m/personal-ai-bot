"""A question passed along the team chart, over the real A2A entrance and with pretend bots."""

import asyncio
from dataclasses import replace
from datetime import timedelta

import pytest

from assistant.application import tracing
from assistant.application.tracing import Tracer
from assistant.application.use_cases.manage_jobs import ManageJobs
from assistant.application.use_cases.orchestrator import Orchestrator, request_id_of
from assistant.application.use_cases.run_chain import RunChain
from assistant.application.use_cases.run_jobs import RunJobs
from assistant.domain.entities.job import Chain as Way
from assistant.domain.entities.job import Job, Target
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import MAX_WORKING, RequestType, Sharing
from tests.unit.company import ID, KARTHIK, KUMARESAN, MIA, PALANI, RAJ, Legs, now
from tests.unit.test_activity import Sink
from tests.unit.test_jobs import CHAT, START, ZONE, FakeJobs
from tests.unit.test_requests import ELI, ERP, MAIL, QUESTION, TEAMS, Company

OFF = dict.fromkeys((ERP, TEAMS, MAIL), Sharing.OFF)
EVERYTHING = dict.fromkeys((ERP, TEAMS, MAIL), Sharing.ALLOW)


class Chain(Company):
    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.legs, self.time, self.told_done = Legs(), now(), []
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
            ID[asker], key, QUESTION, [ID[p] for p in about], direct, self.time_at(days)
        )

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


def test_only_what_is_missing_goes_on_in_the_askers_own_words(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- Is the banner approved"}
        result = await firm.passed(ELI)
        assert [a[0] for a in firm.bots.asked] == [KUMARESAN, ELI]
        asked = firm.bots.asked[1][2]
        assert asked.startswith(QUESTION) and asked.endswith("missing:\n- Is the banner approved")
        ((question, said),) = firm.bots.combined
        assert question == QUESTION and [name for name, _ in said] == ["Kumaresan S", "Eli Thomas"]
        assert result.text == "SUMMARY of 2" and firm.store.requests == {}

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


def test_the_member_sees_who_began_it_and_decides(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- mail", ELI: "- mail"}
        result = await firm.passed(ELI)
        assert not result.done and result.waiting_for == ["Eli Thomas"]
        assert "kumaresan@x.com says" in result.text  # what is known already
        (request,) = await firm.store.waiting(ID[ELI])
        assert (request.requester, request.origin) == (ID[KUMARESAN], ID[KARTHIK])
        assert request.question.endswith("- mail") and set(request.topics) == {TEAMS, MAIL}
        await firm.answers(ELI)
        result = await firm.look(ELI)
        assert result.done and result.text == "SUMMARY of 2"
        said = dict(firm.bots.combined[0][1])["Eli Thomas"]
        assert "My own words.\n(Sent by Eli Thomas.)" in said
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
        assert result.text == "SUMMARY of 2"  # what both had answered by then

    asyncio.run(test())


def test_two_teams_give_two_reports(firm):
    async def test():
        firm.bots.gaps = {KUMARESAN: "- all", PALANI: "- all"}
        firm.bots.fails = {MIA: [ConnectionError("away")]}
        firm.store.choices[ID[MIA]] = {TEAMS: Sharing.OFF, MAIL: Sharing.OFF}
        result = await firm.passed(ELI, RAJ, MIA)
        assert len(firm.bots.combined) == 2
        assert sorted(len(said) for _, said in firm.bots.combined) == [2, 2]
        assert result.text.count("SUMMARY") == 2
        assert "- Mia Rao: the assistant could not answer" in result.text
        for _, _, question, _ in firm.bots.asked:  # nobody sees another's answer
            assert "says" not in question

    asyncio.run(test())


def test_a_ceo_gets_one_summary_written_right_below(firm):
    """Four levels: the summary is made once, from everyone's own words."""

    async def test():
        firm.org.put(KARTHIK, "spm")
        firm.org.put(RAJ, "ceo")
        firm.org.put(PALANI, "pm", KARTHIK)
        firm.org.put(KUMARESAN, "tl", PALANI)
        firm.org.put(KARTHIK, "spm", RAJ)
        firm.bots.gaps = {p: "- all" for p in (KARTHIK, PALANI, KUMARESAN)}
        result = await firm.passed(ELI, asker=RAJ)
        assert [a[0] for a in firm.bots.asked] == [KARTHIK, PALANI, KUMARESAN, ELI]
        ((_, said),) = firm.bots.combined
        assert [name for name, _ in said] == ["Karthik V", "Palani M", "Kumaresan S", "Eli Thomas"]
        assert said[3][1] == "eli@x.com says: fine.\n(From Eli Thomas's ERP.)"
        assert result.text == "SUMMARY of 4"
        assert all(question.startswith(QUESTION) for _, _, question, _ in firm.bots.asked)
        top = [leg for leg in firm.legs.rows.values() if leg.summary]
        assert [leg.owner for leg in top] == [ID[KARTHIK]]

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
