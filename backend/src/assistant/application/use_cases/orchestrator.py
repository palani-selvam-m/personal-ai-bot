"""The one door between two people's bots.

`requester` and `owner` passed as the person acting must come from that person's sign-in or from
the signed pass of the call, never from a message or a model. No model takes part here.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from uuid import UUID, uuid4, uuid5

from assistant.application import tracing
from assistant.application.ports.requests import (
    BotAnswer,
    BotRequest,
    Exchange,
    LegStore,
    Member,
    OrgDirectory,
    Reply,
    RequestStore,
    Responder,
)
from assistant.domain.entities.leg import Leg
from assistant.domain.errors import Busy, DomainError
from assistant.domain.policies.access import (
    ANSWER_TIME,
    LABELS,
    MAX_TEXT,
    MAX_WAITING,
    SOURCES,
    Outcome,
    RequestType,
    decide,
)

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

    async def ask(self, requester: str, bot_id: str, question: str, leg_id: str = "") -> Reply:
        """Answers from what the owner always shares, and names what they decide on."""
        owner = await self._owner(bot_id)
        question = _checked(question)
        leg = await self._leg(requester, owner, leg_id)
        origin = await self._origin(leg)
        outcomes = await self._outcomes(requester, owner, leg, leg_id)
        open_ = [t for t, o in outcomes.items() if o is Outcome.ALLOWED]
        asks = [t for t, o in outcomes.items() if o is Outcome.NEEDS_OWNER]
        if not open_ and not asks:
            await self._refused(requester, owner, question, origin)
            return REFUSED
        if leg and leg.about:  # about someone further down, who is asked next: no card for this one
            asks = []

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
        if not open_:
            outcome = Outcome.NEEDS_OWNER if asks else "not_connected"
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
            )
            return Reply("answered", can_ask=asks, warnings=warnings)
        try:
            with self._tracer.of(owner).trace("colleague", "answer at once"):
                answer = await self._answer(
                    origin or requester, owner, question, open_, leg.about if leg else []
                )
        except Exception as error:
            log.warning("A bot could not answer: %s", type(error).__name__)
            reason = "took too long" if isinstance(error, TimeoutError) else "could not answer"
            note = " ".join([*warnings, f"The assistant {reason}."])
            await self._keep(
                requester, owner, question, open_, "failed", note=note,
                key=leg.id if leg else "", origin=origin,
            )  # fmt: skip
            return Reply("failed", can_ask=asks, warnings=[*warnings, f"The assistant {reason}."])
        warnings += answer.warnings
        await self._keep(
            requester, owner, question, open_, Outcome.ALLOWED, answer.text, " ".join(warnings),
            key=leg.id if leg else "", origin=origin,
        )  # fmt: skip
        return Reply("answered", answer.text, open_, asks, warnings)

    async def ask_owner(
        self,
        requester: str,
        bot_id: str,
        question: str,
        topics: list[RequestType],
        key: str,
        leg_id: str = "",
    ) -> Reply:
        """Puts the question to the owner. Nothing is answered until they press Send."""
        owner = await self._owner(bot_id)
        found = await self._mine(requester, owner, key)
        if found:
            return _standing(found)
        question = _checked(question)
        leg = await self._leg(requester, owner, leg_id)
        origin = await self._origin(leg)
        outcomes = await self._outcomes(requester, owner, leg, leg_id)
        topics = [
            t for t in topics if outcomes.get(t) in (Outcome.NEEDS_OWNER, Outcome.ALLOWED)
        ]
        if not topics:
            await self._refused(requester, owner, question, origin)
            return REFUSED
        waiting = [r for r in await self._store.waiting(owner) if r.requester == requester]
        if len(waiting) >= MAX_WAITING:
            return Reply("refused", f"{MAX_WAITING} of your questions already wait for an answer.")
        request, new = await self._store.create(
            request_id_of(requester, key), requester, owner, topics, question, leg, origin
        )
        if new:
            with tracing.step("colleague", "question put"):
                pass
            await self._keep(
                requester, owner, question, topics, Outcome.NEEDS_OWNER, key=request.id,
                origin=origin,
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
            request.question,
            request.topics,
            status,
            text if send else "",
            key=request_id,
            origin=request.origin,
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
        request = await self._store.redraft(owner, request_id)
        if not request:
            raise DomainError("That question is not waiting for a new draft.")
        self._start_draft(request)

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
        draft, note = "", ""
        try:
            with self._tracer.of(request.owner).trace(
                "draft", "for a colleague", cause=request.trace, apart=True
            ):
                answer = await self._answer(
                    request.origin or request.requester,
                    request.owner,
                    request.question,
                    request.topics,
                )
            draft, note = answer.text, " ".join(answer.warnings)
        except Exception as error:  # never repeated by itself: every attempt costs tokens
            log.warning("No draft: %s", type(error).__name__)
            why = (
                "Your assistant's AI is away or at its limit, so there is no draft yet."
                if isinstance(error, Busy)
                else "No draft could be prepared."
            )
            note = f"{why} Try again, or write the answer yourself."
        try:
            await self._store.save_draft(request.id, draft, note)
        except DomainError as error:
            log.warning("A draft was not saved: %s", error)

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
    ) -> None:
        """So that the owner can see what was asked about them, and what was said."""
        key = key or str(uuid4())
        await self._store.save_exchange(
            owner, Exchange(key, requester, question, answer, note, origin=origin)
        )
        for topic in topics:
            await self._store.record(requester, owner, topic, outcome, key, origin)

    async def _refused(self, requester: str, owner: str, question: str, origin: str) -> None:
        await self._keep(
            requester, owner, question, [RequestType.QUESTION], Outcome.DENIED, origin=origin
        )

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
        people = await self._store.people([requester, owner, *about])
        asker, name = (_name(people.get(person)) for person in (requester, owner))
        async with asyncio.timeout(ANSWER_TIME.total_seconds()):
            return await self._responder.answer(
                owner, asker, name, question, sources, [_name(people.get(p)) for p in about]
            )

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
