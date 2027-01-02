"""The one door between two people's bots.

`requester` and `owner` passed as the person acting must come from that person's sign-in or from
the signed pass of the call, never from a message or a model. No model takes part here.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4, uuid5

from assistant.application import tracing
from assistant.application.breaker import STOPPED, Breaker
from assistant.application.patience import patient
from assistant.application.ports.requests import (
    BotAnswer,
    BotRequest,
    Checked,
    Exchange,
    LegStore,
    Line,
    Member,
    OrgDirectory,
    Reply,
    RequestStore,
    Responder,
)
from assistant.application.ports.turns import Turns
from assistant.domain.entities.leg import Leg
from assistant.domain.entities.timeline import Step
from assistant.domain.errors import Busy, DomainError
from assistant.domain.policies.access import (
    ANSWER_TIME,
    LABELS,
    MAX_TALK,
    MAX_TEXT,
    MAX_WAITING,
    MOST_TIME,
    SOURCES,
    Outcome,
    RequestType,
    decide,
    may_put,
    worded,
)
from assistant.domain.policies.goal import is_marked, mark
from assistant.domain.policies.jobs import MAX_DURATION

NOT_CERTAIN = " (not certain)"
NOTHING = "The assistant found nothing that answers it."
KEYS = UUID("6f6b7f0e-7b0c-4a55-9d2e-0a8f4a7f7c11")
REFUSED = Reply("refused", "This is not shared with you.")
log = logging.getLogger("assistant")


def request_id_of(requester: str, key: str) -> str:
    """The same question of the same person always has the same ID, so it exists only once."""
    return str(uuid5(KEYS, f"{requester}\n{key}"))


@dataclass
class _Asked:
    """One question at the door."""

    requester: str
    owner: str
    question: str
    wanted: str  # the same with what is answered marked, if anything is
    began: datetime
    leg: Leg | None = None
    origin: str = ""

    @property
    def text(self) -> str:
        return worded(self.question, self.wanted)


class Orchestrator:
    def __init__(
        self,
        org: OrgDirectory,
        store: RequestStore,
        responder: Responder,
        tell_asker: Callable[[str, str], Awaitable[None]] | None = None,
        tracer: tracing.Tracer | None = None,
        legs: LegStore | None = None,
        wake: Callable[[str], Awaitable[None]] | None = None,
        turns: Turns | None = None,  # without it there is only this server
        breaker: Breaker | None = None,
    ) -> None:
        self._breaker = breaker or Breaker()
        self._turns = turns
        self._legs = legs  # questions that are passed along the chart
        self._wake = wake  # goes on with such a question once its owner has decided
        self._org = org
        self._store = store
        self._responder = responder
        self._tell_asker = tell_asker  # so that they need not wait for their next look
        self._tracer = tracer or tracing.Tracer()
        self._drafts: set[asyncio.Task] = set()
        self._telling: set[asyncio.Task] = set()

    # Called by another person's bot

    async def ask(
        self, requester: str, bot_id: str, question: str, leg_id: str = "", wanted: str = ""
    ) -> Reply:
        """Answers from what the owner always shares, if that is complete and certain.

        Otherwise it goes to the people below, or to the owner on a card.
        """
        began = datetime.now(UTC)
        owner = await self._owner(bot_id)
        asked = _Asked(requester, owner, _checked(question), _short(wanted), began)
        leg = asked.leg = await self._leg(requester, owner, leg_id)
        asked.origin = await self._origin(leg)
        outcomes = await self._outcomes(requester, owner, leg, leg_id)
        if leg and leg.notice and outcomes:  # it reads nothing, so what they share is no matter
            made = await self._mine(requester, owner, leg.id)
            return _standing(made) if made else await self._bring(asked)
        open_ = [t for t, o in outcomes.items() if o is Outcome.ALLOWED]
        asks = [t for t, o in outcomes.items() if o is Outcome.NEEDS_OWNER]
        if not open_ and not asks:
            await self._refused(requester, owner, asked.question, asked.origin)
            return REFUSED
        if leg and (made := await self._mine(requester, owner, leg.id)):
            return _standing(made)  # the app stopped right after the card was made
        about = leg.about if leg else []  # further down, and asked next: no card for this one

        connected = await self._responder.connected(owner)
        warnings = [f"{LABELS[t]} is not connected." for t in open_ if not _sources(t, connected)]
        missing = [t for t in (*open_, *asks) if not _sources(t, connected)]
        open_ = [t for t in open_ if t not in missing]
        asks = [t for t in asks if t not in missing]
        # Here the asker is above the owner, so what is denied is what the owner switched off.
        off = [t for t, o in outcomes.items() if o is Outcome.DENIED]
        if asks or off:
            useful = await self._responder.useful(asked.text, [*asks, *off])
            asks = [t for t in asks if t in useful]
            off = [t for t in off if t in useful]
            warnings += [f"{LABELS[t]} is set to “Don’t share”." for t in off]
        asks = [] if about else [*asks, RequestType.QUESTION]
        whole = [asked.question]
        if not open_:
            # Only what is never shared could tell, so there is nothing to ask the owner either.
            only_off = off and not missing and asks == [RequestType.QUESTION]
            checked = Checked([], False, closed=whole) if only_off else Checked(whole, False)
            return await self._give(asked, BotAnswer(""), checked, asks, off, warnings)
        by_hand = await asyncio.to_thread(self._breaker.stopped_by_hand)
        if by_hand or not self._breaker.may_try():
            # Nothing is looked up now, so it goes to the owner or on to the people below.
            return await self._give(
                asked, BotAnswer(""), Checked(whole, False), asks, [], [*warnings, STOPPED],
                failed=True,
            )  # fmt: skip
        try:
            with self._tracer.of(owner).trace("colleague", "answer at once"):
                answer = await self._answer(
                    asked.origin or requester, owner, asked.text, open_, about
                )
                self._breaker.worked()
                checked = await self._review(
                    asked.text, answer, whole, not about, [] if about else off
                )
        except asyncio.CancelledError:
            self._breaker.gave_up()
            raise
        except Exception as error:
            self._breaker.failed()
            log.warning("A bot could not answer: %s", type(error).__name__)
            reason = "took too long" if isinstance(error, TimeoutError) else "could not answer"
            warnings.append(f"The assistant {reason}.")
            return await self._give(
                asked, BotAnswer(""), Checked(whole, False), asks, [], warnings, failed=True
            )
        warnings += answer.warnings + _unread(answer.failed)
        return await self._give(asked, answer, checked, asks, off, warnings)

    async def _bring(self, asked: "_Asked") -> Reply:
        """A message to confirm: it goes to the owner as it is, or past them to people below."""
        if not asked.leg.about:
            return await self._put(asked, [RequestType.QUESTION], asked.leg.id, "")
        await self._keep(
            asked.requester, asked.owner, asked.question, [RequestType.QUESTION], Outcome.ALLOWED,
            key=asked.leg.id, origin=asked.origin, steps=[("received", {"at": asked.began})],
        )  # fmt: skip
        return Reply("answered")

    async def _give(
        self,
        asked: "_Asked",
        answer: BotAnswer,
        checked: Checked,
        asks: list[RequestType],
        off: list[RequestType],
        warnings: list[str],
        failed: bool = False,
    ) -> Reply:
        """Decides what of an answer goes back now. `asks`: what the owner can be asked about, or
        nothing if people below are asked next.

        It was found only in what the owner always shares. So a part that is certain goes back at
        once, and only what is open waits for the owner. If anything is in doubt, all of it is
        held: the doubtful words cannot be cut out of the text. A question that is passed along the
        chart is held whole as well, unless it is the lead of someone who is asked next.
        """
        text = answer.text if checked.facts else ""  # "I cannot see it" is no answer
        if checked.unsure and not asks:
            text, checked = "", Checked([asked.question], False)
        doubts, rest = _doubts(checked), asked.wanted
        if text and checked.answered:
            _, name = await self._names(asked.requester, asked.owner)
            still = [*checked.open, *checked.unsure, *checked.closed]
            whole = asked.wanted if is_marked(asked.wanted) else asked.question
            rest = mark(whole, checked.answered, still, f"{name}'s agent")
        # Where it really looked, not everything it was allowed to look in.
        looked = _topics(set(answer.looked))
        read = _topics(set(answer.looked) - set(answer.failed)) if text else []
        found = "none" if not text else "unsure" if checked.unsure else "part"
        found = "all" if text and not doubts and not checked.closed else found
        if checked.closed:
            text = "\n\n".join(filter(None, [text, _not_shared(off, checked.closed)]))
        note, said = " ".join(warnings), {"looked": looked, "found": "" if failed else found}
        look = [("looked", {"places": [t.value for t in looked], "found": found, "note": note})]
        steps = [("received", {"at": asked.began}), *(look if looked else [])]
        hold = bool(doubts and asks)
        why = {} if looked else {"note": note}
        if hold and asked.leg:
            seen = answer if answer.text or failed else None
            reply = await self._put(
                asked, asks, asked.leg.id, rest, text, note, steps, seen, _open(asked, doubts)
            )
            if reply.state != "waiting":
                return reply
            return replace(reply, warnings=warnings, open=doubts, **said)
        # What is certain, when the rest only has to wait for the owner.
        sure = bool(hold and text and checked.answered and not checked.unsure)
        if hold and not sure:  # the asker has not decided yet whether to put it to them
            back, text = ("held", why), ""
            asks = [*asks, *read]  # so that what was found is found again for the card
        elif text:
            back = ("returned", {"to": asked.requester, "text": text})
        else:
            back = ("failed", why)
            warnings = [*warnings, NOTHING] if looked else warnings
        outcome = "failed" if failed else Outcome.NEEDS_OWNER if hold else Outcome.ALLOWED
        if not hold and not failed and not read:
            outcome = Outcome.DENIED if checked.closed else outcome if looked else "not_connected"
        await self._keep(
            asked.requester, asked.owner, asked.question, looked or [RequestType.QUESTION], outcome,
            text, " ".join(warnings), key=asked.leg.id if asked.leg else "", origin=asked.origin,
            steps=[*steps, back],
        )  # fmt: skip
        if sure:  # the card may still need the same source for the open part
            asks = [*asks, *(t for t in read if t not in asks)]
        return Reply(
            "failed" if failed else "answered",
            text,
            read if text else [],
            asks if hold else [],
            warnings,
            open=doubts,
            rest=rest,
            **said,
        )

    async def ask_owner(
        self,
        requester: str,
        bot_id: str,
        question: str,
        topics: list[RequestType],
        key: str,
        leg_id: str = "",
        wanted: str = "",
        until: datetime | None = None,
    ) -> Reply:
        """Puts the question to the owner. Nothing is answered until they press Send. `until`: how
        long the asker waits, who may change that while it waits."""
        owner = await self._owner(bot_id)
        now = datetime.now(UTC)
        if until and not now < until <= now + MAX_DURATION:
            until = None
        found = await self._mine(requester, owner, key)
        if found:
            if until and not found.leg and found.expires_at != until:
                await self._store.extend(requester, found.id, until)
            return _standing(found)
        asked = _Asked(requester, owner, _checked(question), _short(wanted), datetime.now(UTC))
        asked.leg = await self._leg(requester, owner, leg_id)
        asked.origin = await self._origin(asked.leg)
        outcomes = await self._outcomes(requester, owner, asked.leg, leg_id)
        topics = [t for t in topics if may_put(outcomes, t)]
        if not topics:
            await self._refused(requester, owner, asked.question, asked.origin)
            return REFUSED
        return await self._put(asked, topics, key, asked.wanted, until=until)

    async def _put(
        self,
        asked: "_Asked",
        topics: list[RequestType],
        key: str,
        wanted: str,
        draft: str = "",
        note: str = "",
        steps: list[tuple[str, dict]] = (),
        seen: BotAnswer | None = None,
        still: str = "",
        until: datetime | None = None,
    ) -> Reply:
        """Makes the card. `draft`: what was found already, which only the owner sees. `seen`: all
        that the assistant said after looking, also if it answers nothing. `still`: the open parts,
        to show on the way of the question."""
        waiting = [
            r for r in await self._store.waiting(asked.owner) if r.requester == asked.requester
        ]
        if len(waiting) >= MAX_WAITING:
            return Reply("refused", f"{MAX_WAITING} of your questions already wait for an answer.")
        request, new = await self._store.create(
            request_id_of(asked.requester, key), asked.requester, asked.owner, topics,
            asked.question, asked.leg, asked.origin, wanted, draft, until,
        )  # fmt: skip
        if new:
            with tracing.step("colleague", "question put"):
                pass
            put = ("put", {"to": asked.owner, "text": still})
            await self._keep(
                asked.requester, asked.owner, asked.question, topics, Outcome.NEEDS_OWNER,
                note=note, key=request.id, origin=asked.origin,
                steps=[*(steps or [("received", {})]), put],
            )  # fmt: skip
            self._start_draft(request, seen, still)
        return _standing(request)

    async def standing(self, requester: str, bot_id: str, request_id: str) -> Reply | None:
        """None for a request that is not there, or is another person's."""
        owner = await self._owner(bot_id)
        request = await self._store.get(request_id)
        if not request or (request.requester, request.owner) != (requester, owner):
            return None
        return _standing(request)

    async def withdraw(self, requester: str, request_id: str) -> None:
        await self._store.withdraw(requester, request_id)

    # Called by the owner, from the page

    async def decide(self, owner: str, request_id: str, send: bool, text: str = "") -> None:
        """The owner's click on Send or Decline. What is sent is the text they had before them."""
        text = text.strip()
        if send and not text:
            raise DomainError("The answer is empty.")
        if len(text) > 2 * MAX_TEXT:
            raise DomainError(f"An answer can have at most {2 * MAX_TEXT} characters.")
        request = await self._store.get(request_id)
        status = "answered" if send else "rejected"
        if not request or not await self._store.decide(
            owner, request_id, status, text if send else ""
        ):
            raise DomainError("That question is not waiting for you.")
        self._tracer.of(owner).event("answer", "send" if send else "decline", cause=request.trace)
        await self._keep(
            request.requester,
            owner,
            request.question,
            request.topics,
            status,
            text if send else "",
            key=request_id,
            origin=request.origin,
            steps=[
                ("received", {"at": request.created_at}),
                ("put", {"at": request.created_at, "to": owner}),
                ("sent", {"to": request.requester, "text": text}) if send else ("declined", {}),
            ],
        )
        if self._tell_asker or request.leg:
            task = asyncio.create_task(self._tell(request))
            self._telling.add(task)
            task.add_done_callback(self._telling.discard)

    async def _tell(self, request: BotRequest) -> None:
        """If this fails, their side finds out by itself within a minute."""
        try:
            if request.leg:
                await self._wake(request.leg)
            else:
                await self._tell_asker(request.requester, request.id)
        except Exception as error:
            log.warning("The asker was not told at once: %s", type(error).__name__)

    # Drafts

    async def redraft(self, owner: str, request_id: str) -> None:
        """The owner's click on Try again. The question stays theirs to answer meanwhile."""
        found = await self._store.get(request_id)
        if found and found.notice:
            raise DomainError("This is a message to confirm. There is nothing to look up.")
        if found and found.owner == owner and found.talk and found.talk[-1].by == "owner":
            # It never got to what the owner told it last, so it does that now.
            request = await self._store.tell(owner, request_id, found.talk, found.draft)
        else:
            request = await self._store.redraft(owner, request_id)
        if not request:
            raise DomainError("That question is not waiting for a new draft.")
        self._start_draft(request)

    async def talk(self, owner: str, request_id: str, text: str, draft: str) -> None:
        """The owner tells their assistant what they know, or where to look. Nothing is sent."""
        text = text.strip()
        if not text:
            raise DomainError("The message is empty.")
        if len(text) > MAX_TEXT or len(draft) > 2 * MAX_TEXT:
            raise DomainError(f"A message can have at most {MAX_TEXT} characters.")
        request = await self._store.get(request_id)
        if not request or request.owner != owner or request.status != "pending":
            raise DomainError("That question is not waiting for you, or a draft is being written.")
        if request.notice:
            raise DomainError("This is a message to confirm. Reply to it directly.")
        if left(request) < 1:
            raise DomainError("That was the last message for this question. Write the answer.")
        said = [*request.talk, Line("owner", text)]
        changed = await self._store.tell(owner, request_id, said, draft.strip())
        if not changed:
            raise DomainError("That question is not waiting for you, or a draft is being written.")
        self._start_draft(changed)

    async def resume(self) -> None:
        """Prepares the drafts that were being written when the app stopped."""
        if self._store.configured:
            try:
                for request in await self._store.drafting():
                    self._start_draft(request)
            except DomainError as error:
                log.warning("Drafts were not resumed: %s", error)

    async def close(self) -> None:
        tasks = [*self._drafts, *self._telling]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _start_draft(
        self, request: BotRequest, seen: BotAnswer | None = None, still: str = ""
    ) -> None:
        task = asyncio.create_task(self._draft_once(request, seen, still))
        self._drafts.add(task)  # the event loop alone would not keep it alive
        task.add_done_callback(self._drafts.discard)

    async def _draft_once(
        self, request: BotRequest, seen: BotAnswer | None, still: str
    ) -> None:
        """Two servers would pay for the same draft twice."""
        if not self._turns:
            return await self._draft(request, seen, still)
        try:
            async with self._turns.only(f"draft:{request.id}") as mine:
                if mine:
                    await self._draft(request, seen, still)
        except DomainError as error:
            log.warning("A draft was not started: %s", error)

    async def _draft(
        self, request: BotRequest, seen: BotAnswer | None = None, still: str = ""
    ) -> None:
        """Only for the owner's eyes. Without one they can still write the answer themselves."""
        draft, note, say = request.draft, "", ""
        try:
            if request.notice:  # its user only reads it
                await self._store.save_draft(request.id, "", "")
                return
        except DomainError as error:
            log.warning("A message was not made ready: %s", error)
            return
        try:
            with self._tracer.of(request.owner).trace(
                "draft", "for a colleague", cause=request.trace, apart=True
            ):
                if request.talk and request.talk[-1].by == "owner":
                    draft, say = await self._go_on(request)
                else:
                    draft, say = await self._look(request, seen, still)
        except Exception as error:  # never repeated by itself: every attempt costs tokens
            log.warning("No draft: %s", type(error).__name__)
            why = (
                "Your assistant's AI is away or at its limit."
                if isinstance(error, Busy)
                else "Your assistant could not finish this."
            )
            note = f"{why} Try again, or write the answer yourself."
        try:
            await self._store.save_draft(request.id, draft, note, say)
        except DomainError as error:
            log.warning("A draft was not saved: %s", error)

    async def _look(
        self, request: BotRequest, seen: BotAnswer | None, still: str = ""
    ) -> tuple[str, str]:
        """A draft, and what the assistant tells the owner: always also what it saw. Without a
        source to look in, that needs no model: the owner is simply asked."""
        owner = request.owner
        shared, leg = await self._shareable(request)
        # The first look adds what waited for the owner to what was found before the card came. A
        # later one starts anew and looks everywhere, because the owner may have repaired something.
        first = not request.talk
        topics = [t for t in request.topics if t in shared] if first else shared
        if first and not seen and not request.draft and not topics:
            topics = shared  # nobody has looked yet, or it is no longer known what they saw
        connected = await self._responder.connected(owner)
        topics = [t for t in topics if _sources(t, connected)]
        wanted = request.wanted if first or not leg else leg.wanted
        question, whole = worded(request.question, wanted), [request.question]
        draft = request.draft if first else ""
        # What the look before the card left open, if nothing is looked up now.
        known = [part.removeprefix("- ") for part in still.splitlines()]
        checked = Checked(known or whole, False)
        failed, read, saw = [], set(), ""
        if first and seen:
            failed, read = seen.failed, set(seen.looked) - set(seen.failed)
            saw = seen.text if read and not draft else ""
        if topics:
            asker = request.origin or request.requester
            answer = await self._answer(asker, owner, question, topics)
            off = [t for t in SOURCES if t not in shared]
            checked = await self._review(question, answer, whole, True, off)
            found, failed = answer.text if checked.facts else "", answer.failed
            saw = "" if found else "\n\n".join(filter(None, [saw, answer.text]))
            told = _not_shared(off, checked.closed) if checked.closed else ""
            draft = "\n\n".join(filter(None, [draft, found, told]))
            read |= set(answer.looked) - set(failed)
        problems = await self._problems(owner, shared, failed)
        if first and seen and not seen.text and not topics:
            problems.append(
                "I could not finish looking. Press “Generate new answer” to let me try."
            )
        looked = [t for t in SOURCES if set(SOURCES[t]) & read]
        return draft, _opening(looked, draft, saw if looked else "", _doubts(checked), problems)

    async def _go_on(self, request: BotRequest) -> tuple[str, str]:
        connected = await self._responder.connected(request.owner)
        shared, _ = await self._shareable(request)
        asker, name = await self._names(request.origin or request.requester, request.owner)
        async with patient(ANSWER_TIME, MOST_TIME):
            told = await self._responder.talk(
                request.owner,
                asker,
                name,
                worded(request.question, request.wanted),
                request.talk,
                request.draft,
                {s for t in shared for s in _sources(t, connected)},
            )
        problems = await self._problems(request.owner, shared, told.failed) if told.failed else []
        return told.draft, "\n\n".join([told.say, *problems])

    async def _shareable(self, request: BotRequest) -> tuple[list[RequestType], Leg | None]:
        """What the owner has not switched off, as they have it now, and the step it is for."""
        leg = await self._leg(request.requester, request.owner, request.leg)
        outcomes = await self._outcomes(request.requester, request.owner, leg, request.leg)
        return [t for t in SOURCES if may_put(outcomes, t)], leg

    async def _problems(
        self, owner: str, topics: list[RequestType], failed: list[str]
    ) -> list[str]:
        """What the owner can repair, and otherwise only what did not work."""
        found = await self._responder.problems(owner, {s for t in topics for s in SOURCES[t]})
        return found or _unread(failed)

    async def _review(
        self,
        question: str,
        answer: BotAnswer,
        whole: list[str],
        own: bool,
        off: list[RequestType] = (),
    ) -> Checked:
        """If it cannot be told, everything counts as open, and the answer is kept."""
        try:
            checked = await self._responder.review(
                question, answer.text, own, [LABELS[t] for t in off],
                [LABELS[t] for t in _topics(set(answer.failed))], answer.evidence,
            )  # fmt: skip
        except Exception as error:
            log.warning("An answer could not be checked: %s", type(error).__name__)
            return Checked(whole)
        if checked.open == [question]:  # all of it, but without the words around the marks
            checked = replace(checked, open=whole)
        nothing_read = not set(answer.looked) - set(answer.failed)
        if checked.facts and (nothing_read or answer.unproven):
            return Checked([], unsure=whole)  # nothing supports it, or not all of it
        return checked if checked.open or checked.closed or checked.facts else Checked(whole, False)

    # Shared

    async def _keep(
        self,
        requester: str,
        owner: str,
        question: str,
        topics: list[RequestType],
        outcome: str,
        answer: str = "",
        note: str = "",
        key: str = "",
        origin: str = "",
        steps: list[tuple[str, dict]] = (),
    ) -> None:
        """So that the owner can see what was asked about them, and what was said. Of a question
        that is passed on, `RunChain` then tells the steps more fully."""
        key = key or str(uuid4())
        names = dict(zip((requester, owner), await self._names(requester, owner), strict=True))
        told = []
        for kind, values in steps:
            to = requester if kind == "received" else values.get("to", "")
            values = {"at": datetime.now(UTC), **values, "to": to, "to_name": names.get(to, "")}
            told.append(Step(kind=kind, who=owner, name=names[owner], **values))
        await self._store.save_exchange(
            owner, Exchange(key, requester, question, answer, note, origin=origin, steps=told)
        )
        for topic in topics:
            await self._store.record(requester, owner, topic, outcome, key, origin)

    async def _refused(self, requester: str, owner: str, question: str, origin: str) -> None:
        await self._keep(
            requester, owner, question, [RequestType.QUESTION], Outcome.DENIED, origin=origin,
            steps=[("received", {}), ("failed", {"note": "Refused. Nothing was shared."})],
        )  # fmt: skip

    async def _leg(self, requester: str, owner: str, leg_id: str) -> Leg | None:
        """The stored step, never what a message says about it. Only for these two, while open."""
        leg = await self._legs.get(leg_id) if leg_id and self._legs else None
        if leg and leg.open and (leg.requester, leg.owner) == (requester, owner):
            return leg
        return None

    async def _origin(self, leg: Leg | None) -> str:
        """Who began it, if that is someone other than the one who asks now."""
        root = await self._legs.get(leg.root) if leg else None
        return root.owner if root and root.owner != leg.requester else ""

    async def _answer(
        self,
        requester: str,
        owner: str,
        question: str,
        topics: list[RequestType],
        about: list[str] = (),
    ) -> BotAnswer:
        connected = await self._responder.connected(owner)
        sources = {s for t in topics for s in _sources(t, connected)}
        if not sources:
            raise DomainError("No source is connected.")
        asker, name, *others = await self._names(requester, owner, *about)
        async with patient(ANSWER_TIME, MOST_TIME):
            answer = await self._responder.answer(owner, asker, name, question, sources, others)
        # Never named or counted: a source that it was not given.
        return replace(answer, looked=[s for s in answer.looked if s in sources])

    async def _names(self, *persons: str) -> list[str]:
        people = await self._store.people(persons)
        return [_name(people.get(person)) for person in persons]

    async def _outcomes(
        self, requester: str, owner: str, leg: Leg | None, leg_id: str
    ) -> dict[RequestType, Outcome]:
        if requester == owner or (leg_id and not leg):
            return {}
        try:
            chart = await self._org.chart()
            # One step at a time. Only a stored click of the asker skips those in between.
            direct = bool(leg and leg.direct and chart.may_ask_directly(requester, owner))
            if not direct and not chart.is_next(requester, owner):
                return {}
            relation = chart.relation(requester, owner)
            chosen = await self._store.sharing(owner)
            return {t: decide(relation, t, chosen.get(t)) for t in SOURCES}
        except Exception as error:  # if the rules cannot be read, nobody gets in
            log.warning("Access rules could not be read: %s", error)
            return {}

    async def _owner(self, bot_id: str) -> str:
        profile = await self._store.profile_of(bot_id)
        if profile is None:
            raise DomainError("There is no such assistant.")
        return profile.owner

    async def _mine(self, requester: str, owner: str, key: str) -> BotRequest | None:
        request = await self._store.get(request_id_of(requester, key))
        return request if request and request.owner == owner else None


def _sources(topic: RequestType, connected: set[str]) -> set[str]:
    return set(SOURCES[topic]) & connected


def left(request: BotRequest) -> int:
    """How many messages the owner still has for this question."""
    return MAX_TALK - sum(line.by == "owner" for line in request.talk)


def _topics(sources: set[str]) -> list[RequestType]:
    return [t for t in SOURCES if set(SOURCES[t]) & sources]


def _unread(failed: list[str]) -> list[str]:
    topics = _topics(set(failed))
    return [f"{LABELS[t][0].upper()}{LABELS[t][1:]} could not be read." for t in topics]


def _doubts(checked: Checked) -> list[str]:
    """Everything that still needs a person."""
    return [*checked.open, *(f"{part}{NOT_CERTAIN}" for part in checked.unsure)]


def _open(asked: _Asked, doubts: list[str]) -> str:
    """The open parts, or nothing if that is all of the question."""
    return "" if doubts == [asked.question] else _bullets(doubts)


def _bullets(parts: list[str]) -> str:
    return "\n".join(p if p.startswith("- ") else f"- {p}" for p in parts)


def _not_shared(off: list[RequestType], parts: list[str]) -> str:
    """Written by code: a model could make "there is none" of it."""
    names = " and ".join(LABELS[t] for t in off)
    verb = "are" if len(off) > 1 else "is"
    return f"This could not be checked, because {names} {verb} not shared:\n{_bullets(parts)}"


def _opening(
    looked: list[RequestType], draft: str, saw: str, doubts: list[str], problems: list[str]
) -> str:
    """The assistant's first words to its owner, around what it saw. They need no model."""
    parts = []
    if looked:
        listed = " and ".join(LABELS[t] for t in looked)
        parts.append(f"I looked in your {listed}. " + (
            "The answer below is what I found." if draft else "I found nothing that answers this."
        ))  # fmt: skip
    elif draft:
        parts.append("The answer below is what I found so far. Nothing was sent yet.")
    if saw and not draft:
        parts.append(f"What I saw:\n{saw}")
    parts += problems
    if doubts:
        if draft:  # otherwise it is all that the card shows above
            parts.append(f"Still open:\n{_bullets(doubts)}")
        parts.append("Can you help me with this? Tell me what you know, or where I should look.")
    else:
        parts.append("Please check it before you send it.")
    return "\n\n".join(parts)


def _short(wanted: str) -> str:
    return wanted.strip()[: 2 * MAX_TEXT]  # with the marks it is longer than the question


def _name(member: Member | None) -> str:
    return (member and (member.name or member.email)) or "a colleague"


def _checked(question: str) -> str:
    question = question.strip()
    if not question:
        raise DomainError("The question is empty.")
    if len(question) > MAX_TEXT:
        raise DomainError(f"A question can have at most {MAX_TEXT} characters.")
    return question


def _standing(request: BotRequest) -> Reply:
    common = {"topics": request.topics, "request_id": request.id}
    match request.status:
        case "drafting" | "pending":
            return Reply("waiting", **common)
        case "answered":
            return Reply("answered", request.answer, **common)
        case "rejected":
            return Reply("refused", "They declined to answer.", **common)
        case "expired":
            return Reply("failed", "They did not answer in time.", **common)
    return Reply("failed", "The question was withdrawn.", **common)
