"""Takes a question along the team chart, one step at a time, and brings the answers back.

Each bot first answers from what its owner always shares, and says what that leaves open. Only the
open parts still count for the people below, but the question itself always goes on whole, with
what is answered marked in it. Where nobody is below, the bot's own user gets a card with
what was found, and nothing goes back before they press Send. On the way back nobody rewords
anything, but each bot that more than one answer comes back to writes a report from them, always
from everyone's own words. The asker's reply is the report right below them; the others are for
whoever looks at how it came about. Every step is a row, so this goes
on after a restart. Whether one bot may ask another is not decided here but at its door, by the
orchestrator.

A question to a whole team goes to everyone in it. The lead's step then answers nothing itself: it
has one step below it for each member and, if they are meant too, one for the lead's own part.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid4, uuid5

from assistant.application import tracing
from assistant.application.ports.requests import (
    BotNetwork,
    Exchange,
    LegStore,
    OrgDirectory,
    Reply,
    RequestStore,
    Responder,
)
from assistant.application.ports.turns import Turns
from assistant.application.use_cases.orchestrator import request_id_of
from assistant.domain.entities.leg import Leg
from assistant.domain.entities.timeline import Step, timeline
from assistant.domain.errors import DomainError, NotAllowed
from assistant.domain.policies.access import (
    CALLS_PER_PERSON,
    LABELS,
    MAX_AI_CALLS,
    MAX_WORKING,
    RequestType,
    for_each,
    worded,
)
from assistant.domain.policies.team_chart import Chart

MAX_ATTEMPTS = 2  # at one step, when the app stopped halfway: each costs tokens
REASONS = {
    "declined": "declined to answer",
    "refused": "does not share this",
    "not_connected": "has nothing connected to look in",
    "failed": "the assistant could not answer",
    "expired": "did not answer in time",
    "withdrawn": "was not asked any more",
}
NO_BOT = "does not use the assistant yet"
log = logging.getLogger("assistant")


@dataclass(frozen=True)
class Standing:
    """How a question stands, for the person who asked it."""

    done: bool
    text: str = ""  # the result, or what is known so far
    answered: bool = False
    waiting_for: list[str] = field(default_factory=list)  # people who still have to press Send
    steps: list[Step] = field(default_factory=list)  # its way so far


OVER_LIMIT = "not asked: the limit of AI calls for one question was reached"


@asynccontextmanager
async def _alone() -> AsyncIterator[bool]:
    yield True


class RunChain:
    def __init__(
        self,
        org: OrgDirectory,
        store: RequestStore,
        legs: LegStore,
        network: BotNetwork,
        responder: Responder,
        tell_asker: Callable[[str, str], Awaitable[None]] | None = None,
        tracer: tracing.Tracer | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        working: int = MAX_WORKING,
        ai_calls: int = MAX_AI_CALLS,
        turns: Turns | None = None,  # without it there is only this server
    ) -> None:
        self._turns = turns
        self._ai_calls = ai_calls
        self._counting = asyncio.Lock()  # bots that start together must not all fit in
        self._org = org
        self._store = store
        self._legs = legs
        self._network = network
        self._responder = responder
        self._tell_asker = tell_asker
        self._tracer = tracer or tracing.Tracer()
        self._now = now
        # Held only while a bot works, never while it waits for others: they need a place too.
        self._places = asyncio.Semaphore(working)
        self._running: dict[str, asyncio.Task] = {}
        self._again: set[str] = set()
        self._telling: set[asyncio.Task] = set()

    # For the asker

    async def look(
        self,
        asker: str,
        key: str,
        question: str,
        about: list[str],
        direct: bool,
        until: datetime,
        wanted: str = "",
        notice: bool = False,
        team: bool = False,
    ) -> Standing:
        """Sends the question on its way the first time, and then says how it stands."""
        root = request_id_of(asker, key)
        tree = await self._legs.tree(root)
        if not tree:
            if direct:
                await self._check_direct(asker, about)
            first = Leg(root, root, "", asker, asker, question, until, about, direct,
                        wanted=wanted, trace=tracing.origin(), notice=notice,
                        team=team)  # fmt: skip
            await self._legs.begin(first)
            tree = [first]
        if tree[0].open:
            if any(leg.open and leg.expires_at != until for leg in tree):
                tree = await self._extend(tree, until)
            self._start(root)
        return await self._standing(tree)

    async def _extend(self, tree: list[Leg], until: datetime) -> list[Leg]:
        """The asker chose another end. The cards come first: if this is cut off, the steps still
        show what is to be done. A step made meanwhile is found at the next look."""
        for leg in tree:
            if leg.status == "waiting" and not leg.is_root:
                request = request_id_of(leg.requester, leg.id)
                await self._store.extend(leg.requester, request, until)
        await self._legs.extend(tree[0].root, until)
        return await self._legs.tree(tree[0].root)

    async def withdraw(self, asker: str, key: str) -> None:
        """The asker needs it no more, or has the result: everything of it goes."""
        root = request_id_of(asker, key)
        if task := self._running.pop(root, None):
            self._again.discard(root)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        tree = await self._legs.tree(root)
        if tree and tree[0].open:  # those it had reached can see that it ended there
            ended = [await self._noted(leg, "withdrawn") if leg.open else leg for leg in tree]
            for leg in ended:
                await self._show(leg, ended)
        for leg in tree:
            if leg.requester != leg.owner and not leg.about:
                await self._store.withdraw(leg.requester, request_id_of(leg.requester, leg.id))
        await self._legs.forget(root)

    # For the orchestrator

    async def wake(self, leg_id: str) -> None:
        """The person asked has decided."""
        if leg := await self._legs.get(leg_id):
            self._start(leg.root)

    async def close(self) -> None:
        tasks = [*self._running.values(), *self._telling]
        self._again.clear()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def settled(self) -> None:
        """Until nothing is being worked on. For tests."""
        while tasks := [t for t in (*self._running.values(), *self._telling) if not t.done()]:
            await asyncio.gather(*tasks, return_exceptions=True)

    # The way

    def _start(self, root: str) -> None:
        if root in self._running:
            self._again.add(root)  # something changed that it may already have passed by
            return
        task = asyncio.create_task(self._run(root))
        self._running[root] = task

        def ended(done: asyncio.Task) -> None:
            if self._running.get(root) is done:
                del self._running[root]
                if root in self._again:
                    self._again.discard(root)
                    self._start(root)

        task.add_done_callback(ended)

    async def _run(self, root: str) -> None:
        try:
            async with self._turns.only(f"chain:{root}") if self._turns else _alone() as mine:
                if mine:  # otherwise another server is at it, and the next look finds out
                    await self._go_on(root)
        except Exception as error:  # their next look starts it again
            log.warning("A question did not get on: %s", type(error).__name__)

    async def _go_on(self, root: str) -> None:
        tree = await self._legs.tree(root)
        if not tree or not tree[0].open:
            return
        first = tree[0]
        with self._tracer.of(first.owner).trace(
            "chain", "pass on", cause=first.trace, apart=True, quiet=True
        ):
            if self._now() >= first.expires_at:
                await self._expire(tree)
            over = await self._work(first)
        if over and self._tell_asker:
            # Apart from this, because they clear the question away, and with it this task.
            task = asyncio.create_task(self._tell(first.owner, root))
            self._telling.add(task)
            task.add_done_callback(self._telling.discard)

    async def _tell(self, asker: str, root: str) -> None:
        """If this fails, their side finds out by itself within a minute."""
        try:
            await self._tell_asker(asker, root)
        except Exception as error:
            log.warning("The asker was not told at once: %s", type(error).__name__)

    async def _work(self, leg: Leg) -> bool:
        """Takes this step as far as it goes now. True once it is over."""
        if leg.status == "new":
            leg = await self._begin(leg) if leg.is_root else await self._ask(leg)
        if leg.status == "waiting":
            leg = await self._look_at_owner(leg)
        if leg.status == "passed":
            below = [c for c in await self._legs.tree(leg.root) if c.parent == leg.id]
            over = await asyncio.gather(*(self._work(child) for child in below))
            if all(over):
                leg = await self._finish(leg)
        return not leg.open

    async def _begin(self, root: Leg) -> Leg:
        if root.direct:
            children = [self._next(root, person, []) for person in root.about]
            await self._tell_skipped(root)
        else:
            children = await self._further(root)
        return await self._pass(root, children)

    async def _pass(self, leg: Leg, children: list[Leg], still: str = "") -> Leg:
        for child in children:
            if child.owner != leg.owner:  # the lead's own part goes to nobody else
                leg = await self._noted(leg, "passed", child.owner, text=still)
        return await self._save(replace(leg, status="passed"), children)

    async def _further(self, leg: Leg, wanted: str = "") -> list[Leg]:
        """The next steps towards the people it is about, by the chart as it is now."""
        chart = await self._org.chart()
        if leg.team:
            return self._to_all(leg, chart)
        through: dict[str, list[str]] = {}
        children = []
        for person in leg.about:
            step = chart.first_step(leg.owner, person)
            if step is None:
                continue  # they have left or moved, and are named as missing
            if step.user_id == person:
                children.append(self._next(leg, person, [], wanted))
            else:
                through.setdefault(step.user_id, []).append(person)
        return children + [self._next(leg, s, people, wanted) for s, people in through.items()]

    def _to_all(self, leg: Leg, chart: Chart) -> list[Leg]:
        """One step for each person right below, and for the lead's own part if that is meant."""
        steps: dict[str, list[str]] = {}
        children = []
        for person in leg.about:
            if person == leg.owner:
                own = self._next(leg, person, [])
                # Whoever asked the lead asks for this too, or their bot would be asking itself.
                own = replace(own, requester=leg.requester, question=for_each(leg.question))
                children.append(own)
            elif step := chart.first_step(leg.owner, person):
                steps.setdefault(step.user_id, []).append(person)
        for step, people in steps.items():
            if people == [step]:
                alone = self._next(leg, step, [])
                children.append(replace(alone, question=for_each(leg.question)))
            else:
                children.append(replace(self._next(leg, step, people), team=True))
        return children

    @staticmethod
    def _next(leg: Leg, owner: str, about: list[str], wanted: str = "") -> Leg:
        return Leg(
            id=str(uuid4()),
            root=leg.root,
            parent=leg.id,
            requester=leg.owner,
            owner=owner,
            question=leg.question,
            expires_at=leg.expires_at,
            about=about,
            direct=leg.direct,
            wanted=wanted or leg.wanted,
            trace=leg.trace,
            notice=leg.notice,
        )

    async def _ask(self, leg: Leg) -> Leg:
        if not leg.trail:  # otherwise the app stopped halfway, and this is the second attempt
            leg = await self._noted(leg, "received", leg.requester)
        if leg.team:  # costs no answer: everyone it is for has a step of their own
            return await self._pass(leg, await self._further(leg))
        reply = await self._reply(leg)
        said = reply.state == "answered" and reply.text
        text = self._from(await self._name(leg.owner), reply) if said else ""
        leg = replace(leg, answer=text, note=" ".join(reply.warnings), attempts=leg.attempts + 1)
        if reply.found:
            places = [t.value for t in reply.looked]
            # If it goes on from here, this is all that shows what this bot had to say itself.
            part = text if reply.open and leg.about else ""
            leg = await self._noted(
                leg, "looked", places=places, found=reply.found, note=leg.note, text=part
            )
        # Nothing if all of it is open: it is shown with the question already.
        still = "\n".join(f"- {part}" for part in reply.open if part != leg.question)
        if reply.state == "waiting":  # its user has it on a card, with whatever was found
            leg = await self._noted(leg, "put", leg.owner, text=still)
            return await self._save(replace(leg, status="waiting"))
        if text and not reply.open:
            return await self._over(leg, "done")
        if leg.about:
            return await self._pass(leg, await self._further(leg, reply.rest), still)
        if text:
            return await self._over(leg, "done")
        nothing = reply.state == "answered"
        return await self._over(
            leg, "not_connected" if nothing else "refused" if reply.state == "refused" else "failed"
        )

    async def _reply(self, leg: Leg) -> Reply:
        """What the bot answers at once, from what its owner always shares."""
        if leg.attempts >= MAX_ATTEMPTS:
            return Reply("failed")
        bot = await self._bot(leg.owner)
        if not bot:
            return Reply("failed", warnings=[NO_BOT])
        async with self._places:
            async with self._counting:
                if not leg.notice and await self._over_limit(leg):  # a notice costs no AI call
                    return Reply("failed", warnings=[OVER_LIMIT])
                # Counted before it starts: if the app stops now, this is an attempt that was paid.
                await self._legs.save(replace(leg, attempts=leg.attempts + 1))
            try:
                return await self._network.ask(
                    leg.requester, bot, leg.question, leg.id, leg.wanted
                )
            except DomainError as error:
                log.warning("A bot could not be asked: %s", type(error).__name__)
                return Reply("failed")

    async def _over_limit(self, leg: Leg) -> bool:
        """From the stored steps, so that it holds after a restart as well."""
        tree = await self._legs.tree(leg.root)
        asked = sum(one.attempts for one in tree if not one.is_root and not one.team)
        return (asked + 1) * CALLS_PER_PERSON > self._ai_calls

    async def _on_card(self, leg: Leg) -> Reply:
        """How it stands with the bot's user. It is on their card already, so this only looks."""
        bot = await self._bot(leg.owner)
        try:
            return await self._network.ask_owner(
                leg.requester, bot, leg.question, [], leg.id, leg.id, leg.wanted
            )
        except DomainError as error:
            log.warning("A card could not be looked at: %s", type(error).__name__)
            return Reply("failed")

    async def _look_at_owner(self, leg: Leg) -> Leg:
        reply = await self._on_card(leg)
        if reply.state == "waiting":
            return leg
        if reply.state == "answered":
            said = reply.text
            if not leg.notice:
                said += f"\n(Sent by {await self._name(leg.owner)}.)"
            leg = replace(leg, answer=said)
            leg = await self._noted(leg, "sent", leg.requester, text=leg.answer)
            return await self._over(leg, "done")
        missed = "declined" if reply.state == "refused" else "expired"
        leg = await self._noted(replace(leg, note=REASONS[missed]), missed)
        return await self._over(leg, missed)

    async def _finish(self, leg: Leg) -> Leg:
        """Everyone below has answered or failed. More than one answer becomes a report."""
        if leg.is_root:
            return await self._save(replace(leg, status="done"))
        tree = await self._legs.tree(leg.root)
        if not any(child.parent == leg.id for child in tree):
            return await self._over(leg, "failed")  # those it is about have left or moved
        said = _said(leg, tree)
        if len(said) > 1:
            # One lead below and nothing to add: the same answers, so the same report.
            same = [c for c in tree if c.parent == leg.id and c.summary and _said(c, tree) == said]
            if same:
                return await self._over(replace(leg, summary=same[0].summary), "done")
            named = [(await self._name(part.owner), part.answer) for part in said]
            try:
                async with self._places:
                    summary = await self._responder.combine(
                        worded(leg.question, leg.wanted), named
                    )
            except Exception as error:
                log.warning("No summary: %s", type(error).__name__)
                summary = ""
            leg = replace(leg, summary=summary.strip() or await self._listed(said))
        return await self._over(leg, "done")

    async def _over(self, leg: Leg, status: str) -> Leg:
        leg = await self._ended(leg, status)
        leg = await self._save(replace(leg, status=status))
        if leg.about and not leg.is_root:  # whoever passes something on can read what came back
            said = _said(leg, await self._legs.tree(leg.root))
            others = [person for person in leg.about if person != leg.owner]
            names = ", ".join([await self._name(person) for person in others])
            root = await self._legs.get(leg.root)
            await self._store.save_exchange(
                leg.owner,
                Exchange(leg.id, leg.requester, leg.question, await self._listed(said),
                         f"Asked about {names}.", origin=root.owner if root else "",
                         steps=timeline(leg, await self._legs.tree(leg.root))),
            )  # fmt: skip
        return leg

    async def _expire(self, tree: list[Leg]) -> None:
        """At the end of the time, whatever is there is the result."""
        for leg in tree:
            if leg.status in ("new", "waiting") and not leg.is_root:
                if leg.status == "waiting":
                    await self._store.withdraw(leg.requester, request_id_of(leg.requester, leg.id))
                    leg = replace(leg, note=REASONS["expired"])
                leg = await self._noted(leg, "expired")
                await self._save(replace(await self._ended(leg, "expired"), status="expired"))
        if tree[0].status == "new":
            await self._save(replace(tree[0], status="passed"))

    async def _save(self, leg: Leg, children: list[Leg] = ()) -> Leg:
        """What is stored counts: a step that has ended in the meantime stays as it is."""
        if await self._legs.save(leg, children):
            await self._show(leg, await self._legs.tree(leg.root))
            return leg
        raise DomainError("That question has ended.")

    # What everyone on the way can see of it

    async def _noted(self, leg: Leg, kind: str, to: str = "", **values) -> Leg:
        """The step with one more line in its trail. Saved with the step itself."""
        name, to_name = await self._name(leg.owner), await self._name(to) if to else ""
        line = Step(self._now(), kind, leg.owner, name, to, to_name, **values)
        return replace(leg, trail=[*leg.trail, line])

    async def _ended(self, leg: Leg, status: str) -> Leg:
        """How the answer went back. What its owner sent or declined is noted already."""
        last = leg.trail[-1].kind if leg.trail else ""
        if leg.is_root or last == "sent":
            return leg
        if leg.team or any(line.kind == "passed" for line in leg.trail):
            said = _said(leg, await self._legs.tree(leg.root))
            if not said:
                return await self._noted(leg, "failed", note="Nobody could answer it.")
            kind = "summed" if leg.summary else "forwarded"
            return await self._noted(leg, kind, leg.requester, text=leg.summary)
        if leg.answer:
            return await self._noted(leg, "returned", leg.requester, text=leg.answer)
        if last in ("declined", "expired"):
            return leg
        known = leg.note in (NO_BOT, OVER_LIMIT)
        why = leg.note if known else REASONS.get(status, REASONS["failed"])
        return await self._noted(leg, "failed", note=why)

    async def _show(self, leg: Leg, tree: list[Leg]) -> None:
        """Brings this up to date for the bot's user and for everyone above. Only for showing,
        so nothing waits for it or fails with it."""
        known = {other.id: other for other in tree}
        try:
            while (leg := known.get(leg.id)) and not leg.is_root:
                kept = [leg.id, request_id_of(leg.requester, leg.id)]  # at once, and on a card
                await self._store.save_steps(leg.owner, kept, timeline(leg, tree))
                leg = known[leg.parent]
        except Exception as error:
            log.warning("The way of a question was not shown: %s", type(error).__name__)

    # Skipping those in between

    async def _check_direct(self, asker: str, about: list[str]) -> None:
        chart = await self._org.chart()
        if not all(chart.may_ask_directly(asker, person) for person in about):
            raise NotAllowed("You cannot ask them directly any more. Ask again in the chat.")

    async def _tell_skipped(self, root: Leg) -> None:
        """They learn that it happened, not what was asked or answered."""
        chart = await self._org.chart()
        asker = await self._name(root.owner)
        for person in root.about:
            for skipped in chart.between(root.owner, person) or []:
                exchange = str(uuid5(NAMESPACE_URL, f"{root.id} {person} {skipped.user_id}"))
                note = f"{asker} asked {await self._name(person)} directly."
                await self._store.save_exchange(
                    skipped.user_id, Exchange(exchange, root.owner, "", "", note)
                )
                await self._store.record(
                    root.owner, skipped.user_id, RequestType.QUESTION, "direct", exchange
                )

    # What the asker reads

    async def _standing(self, tree: list[Leg]) -> Standing:
        root = tree[0]
        said = [leg for leg in tree if leg.answer]
        if root.open:
            waiting = [await self._name(leg.owner) for leg in tree if leg.status == "waiting"]
            return Standing(
                False, await self._listed(said), bool(said), waiting, timeline(root, tree)
            )
        if root.notice:  # only one person is told on each way, so this is one line
            lines = [f"**{await self._name(leg.owner)}**: {leg.answer}" for leg in said]
            lines += await self._unanswered(tree)
            return Standing(True, "\n".join(lines), bool(said), steps=timeline(root, tree))
        parts = []
        tops = [leg for leg in tree if leg.is_top]
        for top in tops:
            below = _said(top, tree)
            if text := top.summary or await self._listed(below):
                if root.team and len(tops) > 1:
                    name = await self._name(top.owner)
                    text = f"**{f'Report of {name}’s team' if top.team else name}**\n\n{text}"
                parts.append(text)
        if missing := await self._unanswered(tree):
            parts.append("**No answer from**\n" + "\n".join(f"- {line}" for line in missing))
        return Standing(True, "\n\n".join(parts), bool(said), steps=timeline(root, tree))

    async def _unanswered(self, tree: list[Leg]) -> list[str]:
        """Counted in code, so that nobody is left out, whatever a summary says."""
        lines, reached = [], set()
        for leg in tree:
            if leg.is_root or leg.about:
                continue
            reached.add(leg.owner)
            if not leg.answer:
                known = leg.note in (NO_BOT, OVER_LIMIT)
                why = leg.note if known else REASONS.get(leg.status, REASONS["failed"])
                lines.append(f"{await self._name(leg.owner)}: {why}")
        complete = {p for leg in tree if leg.about and leg.answer and leg.status == "done"
                    and not any(c.parent == leg.id for c in tree) for p in leg.about}  # fmt: skip
        for person in tree[0].about:
            if person not in reached | complete:
                lines.append(f"{await self._name(person)}: could not be reached on the team chart")
        return lines

    async def _listed(self, said: list[Leg]) -> str:
        if len(said) == 1:
            return said[0].answer
        return "\n\n".join([f"**{await self._name(s.owner)}**: {s.answer}" for s in said])

    @staticmethod
    def _from(name: str, reply: Reply) -> str:
        if not reply.topics:  # it only says what is not shared
            return reply.text
        sources = " and ".join(LABELS[t] for t in reply.topics)
        return f"{reply.text}\n(From {name}'s {sources}.)"

    async def _bot(self, owner: str) -> str:
        profile = (await self._store.profiles([owner])).get(owner)
        return profile.bot_id if profile else ""

    async def _name(self, person: str) -> str:
        found = (await self._store.people([person])).get(person)
        return (found and (found.name or found.email)) or "a colleague"


def _said(leg: Leg, tree: list[Leg]) -> list[Leg]:
    """This step's answer and all those below it, from the top, exactly as they were given."""
    found = [leg] if leg.answer else []
    for child in tree:
        if child.parent == leg.id:
            found += _said(child, tree)
    return found
