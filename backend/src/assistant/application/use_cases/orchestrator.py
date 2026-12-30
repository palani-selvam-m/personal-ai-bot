"""The one door between two people's bots.

`requester` and `owner` passed as the person acting must come from that person's sign-in or from
the signed pass of the call, never from a message or a model. No model takes part here.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4, uuid5

from assistant.application import tracing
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
from assistant.domain.entities.leg import Leg
from assistant.domain.entities.timeline import Step
from assistant.domain.errors import Busy, DomainError
from assistant.domain.policies.access import (
    ANSWER_TIME,
    LABELS,
    MAX_TALK,
    MAX_TEXT,
    MAX_WAITING,
    SOURCES,
    Outcome,
    RequestType,
    decide,
    may_put,
    worded,
)

NOTHING = "The assistant found nothing that answers it."
KEYS = UUID("6f6b7f0e-7b0c-4a55-9d2e-0a8f4a7f7c11")
REFUSED = Reply("refused", "This is not shared with you.")
log = logging.getLogger("assistant")


def request_id_of(requester: str, key: str) -> str:
    """The same question of the same person always has the same ID, so it exists only once."""
    return str(uuid5(KEYS, f"{requester}\n{key}"))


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
    ) -> None:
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
        """Answers from what the owner always shares, and says what that leaves open.

        An open part is never the end: it goes to the people below, or to the owner on a card.
        """
        began = datetime.now(UTC)
        owner = await self._owner(bot_id)
        whole = [wanted or question]
        question = worded(_checked(question), _short(wanted))
        leg = await self._leg(requester, owner, leg_id)
        origin = await self._origin(leg)
        outcomes = await self._outcomes(requester, owner, leg, leg_id)
        open_ = [t for t, o in outcomes.items() if o is Outcome.ALLOWED]
        asks = [t for t, o in outcomes.items() if o is Outcome.NEEDS_OWNER]
        if not open_ and not asks:
            await self._refused(requester, owner, question, origin)
            return REFUSED
        about = leg.about if leg else []  # further down, and asked next: no card for this one

        connected = await self._responder.connected(owner)
        warnings = [f"{LABELS[t]} is not connected." for t in open_ if not _sources(t, connected)]
        open_ = [t for t in open_ if _sources(t, connected)]
        asks = [t for t in asks if _sources(t, connected)]
        # Here the asker is above the owner, so what is denied is what the owner switched off.
        off = [t for t, o in outcomes.items() if o is Outcome.DENIED]
        if asks or off:
            useful = await self._responder.useful(question, [*asks, *off])
            asks = [t for t in asks if t in useful]
            warnings += [f"{LABELS[t]} is set to “Never share”." for t in off if t in useful]
        ask_them = [] if about else [*asks, RequestType.QUESTION]
        if not open_:
            outcome = Outcome.NEEDS_OWNER if ask_them else "not_connected"
            # With a card, the asker may still put it to the owner. That is an exchange of its own.
            await self._keep(
                requester,
                owner,
                question,
                [RequestType.QUESTION],
                outcome,
                note=" ".join(warnings),
                key=leg.id if leg else "",
                origin=origin,
                steps=[("received", {"at": began}), ("held" if ask_them else "failed",
                       {"note": " ".join(warnings)})],
            )  # fmt: skip
            return Reply("answered", can_ask=ask_them, warnings=warnings, open=whole)
        try:
            with self._tracer.of(owner).trace("colleague", "answer at once"):
                answer = await self._answer(origin or requester, owner, question, open_, about)
                checked = await self._review(question, answer.text, whole, own=not about)
        except Exception as error:
            log.warning("A bot could not answer: %s", type(error).__name__)
            reason = "took too long" if isinstance(error, TimeoutError) else "could not answer"
            note = " ".join([*warnings, f"The assistant {reason}."])
            await self._keep(
                requester, owner, question, open_, "failed", note=note,
                key=leg.id if leg else "", origin=origin,
                steps=[("received", {"at": began}), ("failed", {"note": note})],
            )  # fmt: skip
            warnings.append(f"The assistant {reason}.")
            return Reply("failed", can_ask=ask_them, warnings=warnings, open=whole)
        warnings += answer.warnings + _unread(answer.failed)
        text, notes = answer.text, warnings
        if not checked.facts:  # "I cannot see it" is no answer, so it is not given as one
            text, notes = "", [*warnings, NOTHING]
        # Where it really looked, not everything it was allowed to look in.
        looked = [t for t in open_ if set(SOURCES[t]) & set(answer.looked)]
        read = [t for t in open_ if set(SOURCES[t]) & (set(answer.looked) - set(answer.failed))]
        found = "none" if not text else "part" if checked.open else "all"
        look = {"places": [t.value for t in looked], "found": found, "note": " ".join(warnings)}
        back = ("returned", {"to": requester, "text": text}) if text else (
            "held" if ask_them else "failed", {})  # fmt: skip
        await self._keep(
            requester, owner, question, looked or [RequestType.QUESTION], Outcome.ALLOWED, text,
            " ".join(notes), key=leg.id if leg else "", origin=origin,
            steps=[("received", {"at": began}), ("looked", look), back],
        )  # fmt: skip
        return Reply(
            "answered",
            text,
            read if text else [],
            ask_them if checked.open else [],
            warnings,
            open=checked.open,
            looked=looked,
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
    ) -> Reply:
        """Puts the question to the owner. Nothing is answered until they press Send."""
        owner = await self._owner(bot_id)
        found = await self._mine(requester, owner, key)
        if found:
            return _standing(found)
        question, wanted = _checked(question), _short(wanted)
        leg = await self._leg(requester, owner, leg_id)
        origin = await self._origin(leg)
        outcomes = await self._outcomes(requester, owner, leg, leg_id)
        topics = [t for t in topics if may_put(outcomes, t)]
        if not topics:
            await self._refused(requester, owner, question, origin)
            return REFUSED
        waiting = [r for r in await self._store.waiting(owner) if r.requester == requester]
        if len(waiting) >= MAX_WAITING:
            return Reply("refused", f"{MAX_WAITING} of your questions already wait for an answer.")
        request, new = await self._store.create(
            request_id_of(requester, key), requester, owner, topics, question, leg, origin, wanted
        )
        if new:
            with tracing.step("colleague", "question put"):
                pass
            await self._keep(
                requester, owner, worded(question, wanted), topics, Outcome.NEEDS_OWNER,
                key=request.id,
                origin=origin,
                steps=[("received", {}), ("put", {"to": owner, "text": wanted})],
            )  # fmt: skip
            self._start_draft(request)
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
            worded(request.question, request.wanted),
            request.topics,
            status,
            text if send else "",
            key=request_id,
            origin=request.origin,
            steps=[
                ("received", {"at": request.created_at}),
                ("put", {"at": request.created_at, "to": owner, "text": request.wanted}),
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

    def _start_draft(self, request: BotRequest) -> None:
        task = asyncio.create_task(self._draft(request))
        self._drafts.add(task)  # the event loop alone would not keep it alive
        task.add_done_callback(self._drafts.discard)

    async def _draft(self, request: BotRequest) -> None:
        """Only for the owner's eyes. Without one they can still write the answer themselves."""
        draft, note, say = request.draft, "", ""
        try:
            with self._tracer.of(request.owner).trace(
                "draft", "for a colleague", cause=request.trace, apart=True
            ):
                if request.talk and request.talk[-1].by == "owner":
                    draft, say = await self._go_on(request)
                else:
                    draft, say = await self._look(request)
        except Exception as error:  # never repeated by itself: every attempt costs tokens
            log.warning("No draft: %s", type(error).__name__)
            why = (
                "Your assistant's AI is away or at its limit, so there is no draft yet."
                if isinstance(error, Busy)
                else "No draft could be prepared."
            )
            note = f"{why} Try again, or write the answer yourself."
        try:
            await self._store.save_draft(request.id, draft, note, say)
        except DomainError as error:
            log.warning("A draft was not saved: %s", error)

    async def _look(self, request: BotRequest) -> tuple[str, str]:
        """A draft, and what the assistant tells the owner. Without a source to look in, that
        needs no model: the owner is simply asked."""
        owner = request.owner
        shared = await self._shareable(request)
        # What is always shared was looked at before the question came here. A second look is
        # everywhere, because the owner may have repaired something.
        topics = shared if request.talk else [t for t in request.topics if t in shared]
        connected = await self._responder.connected(owner)
        topics = [t for t in topics if _sources(t, connected)]
        question = worded(request.question, request.wanted)
        whole = [request.wanted or request.question]
        draft, checked, failed, read = "", Checked(whole, False), [], set()
        if topics:
            asker = request.origin or request.requester
            answer = await self._answer(asker, owner, question, topics)
            checked = await self._review(question, answer.text, whole, own=True)
            draft, failed = answer.text if checked.facts else "", answer.failed
            read = set(answer.looked) - set(failed)
        problems = await self._problems(owner, shared, failed)
        looked = [t for t in topics if set(SOURCES[t]) & read]
        return draft, _opening(looked, draft, checked, problems)

    async def _go_on(self, request: BotRequest) -> tuple[str, str]:
        connected = await self._responder.connected(request.owner)
        shared = await self._shareable(request)
        asker, name = await self._names(request.origin or request.requester, request.owner)
        async with asyncio.timeout(ANSWER_TIME.total_seconds()):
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

    async def _shareable(self, request: BotRequest) -> list[RequestType]:
        """What the owner has not switched off, as they have it now."""
        leg = await self._leg(request.requester, request.owner, request.leg)
        outcomes = await self._outcomes(request.requester, request.owner, leg, request.leg)
        return [t for t in SOURCES if may_put(outcomes, t)]

    async def _problems(
        self, owner: str, topics: list[RequestType], failed: list[str]
    ) -> list[str]:
        """What the owner can repair, and otherwise only what did not work."""
        found = await self._responder.problems(owner, {s for t in topics for s in SOURCES[t]})
        return found or _unread(failed)

    async def _review(self, question: str, answer: str, whole: list[str], own: bool) -> Checked:
        """If it cannot be told, everything counts as open, and the answer is kept."""
        try:
            checked = await self._responder.review(question, answer, own)
        except Exception as error:
            log.warning("An answer could not be checked: %s", type(error).__name__)
            return Checked(whole)
        return checked if checked.open or checked.facts else Checked(whole, False)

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
        async with asyncio.timeout(ANSWER_TIME.total_seconds()):
            return await self._responder.answer(owner, asker, name, question, sources, others)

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


def _unread(failed: list[str]) -> list[str]:
    topics = [t for t in SOURCES if set(SOURCES[t]) & set(failed)]
    return [f"{LABELS[t][0].upper()}{LABELS[t][1:]} could not be read." for t in topics]


def _opening(
    looked: list[RequestType], draft: str, checked: Checked, problems: list[str]
) -> str:
    """The assistant's first words to its owner. Written by code: they cost nothing."""
    parts = []
    if looked:
        listed = " and ".join(LABELS[t] for t in looked)
        parts.append(f"I looked in your {listed}. " + (
            "The answer below is what I found." if draft else "I found nothing that answers this."
        ))  # fmt: skip
    parts += problems
    if checked.open:
        if draft:  # otherwise it is all that the card shows above
            still = "\n".join(p if p.startswith("- ") else f"- {p}" for p in checked.open)
            parts.append(f"Still open:\n{still}")
        parts.append("Can you help me with this? Tell me what you know, or where I should look.")
    else:
        parts.append("Please check it before you send it.")
    return "\n\n".join(parts)


def _short(wanted: str) -> str:
    return wanted.strip()[:MAX_TEXT]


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
