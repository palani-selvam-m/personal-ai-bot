"""What happened to a question on its way, told the same way to everyone it passed.

Each bot notes only its own steps. What someone sees are those of their own bot and of all the
bots below it, so nobody learns more than what came back to them anyway.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from hashlib import sha256
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from assistant.domain.entities.leg import Leg

Kind = Literal[
    "received",  # `who` got it from `to`
    "looked",  # in `places`
    "passed",  # on to `to`
    "put",  # to the bot's own user
    "sent",  # by that user, to `to`
    "returned",  # by the bot itself, to `to`
    "forwarded",  # the answers from below, unchanged
    "summed",  # one report of them
    "declined", "expired", "failed", "withdrawn",
    "held",  # nothing was shared yet, but the asker may put it to the user
]  # fmt: skip
Found = Literal["", "all", "part", "none", "unsure"]


@dataclass(frozen=True)
class Step:
    at: datetime
    kind: Kind
    who: str  # whose bot, by ID. Never sent to a page
    name: str
    to: str = ""
    to_name: str = ""
    places: list[str] = field(default_factory=list)  # request types: where it really looked
    found: Found = ""
    text: str = ""  # what was answered, or which parts went on
    note: str = ""
    depth: int = 0  # of a question to a team: how far below the first bot


def timeline(leg: "Leg", tree: "list[Leg]") -> list[Step]:
    """The steps of this bot, with those of everyone below it in their place."""
    if leg.team:
        return _by_team(leg, tree)
    below = [
        [s for s in timeline(child, tree) if (s.kind, s.who) != ("received", child.owner)]
        for child in tree
        if child.parent == leg.id
    ]
    # By structure and not only by the clock, which can show the same time for several steps.
    last = max((i for i, s in enumerate(leg.trail, 1) if s.kind == "passed"), default=0)
    if not below or not last:
        return list(leg.trail)
    return [*leg.trail[:last], *_merged(below), *leg.trail[last:]]


def _by_team(leg: "Leg", tree: "list[Leg]") -> list[Step]:
    """Person by person and not by the clock: each works at the same time as the others."""
    passed = {s.to: s for s in leg.trail if s.kind == "passed"}
    steps = [s for s in leg.trail if s.kind == "received"]
    children = [child for child in tree if child.parent == leg.id]
    for child in sorted(children, key=lambda c: c.owner != leg.owner):
        below = [s for s in timeline(child, tree) if (s.kind, s.who) != ("received", child.owner)]
        if child.owner == leg.owner:  # the lead's own part goes into the lead's report
            steps += [
                replace(s, to=s.who, to_name=s.name) if s.kind in ("returned", "sent") else s
                for s in below
            ]
            continue
        steps += [passed[child.owner]] if child.owner in passed else []
        steps += [replace(s, depth=s.depth + 1) for s in below]
    return steps + [s for s in leg.trail if s.kind not in ("received", "passed")]


def _merged(lists: list[list[Step]]) -> list[Step]:
    return sorted((s for steps in lists for s in steps), key=lambda s: s.at)


def ref(who: str) -> str:
    """Tells people of a timeline apart on a page, and finds their picture. Not their ID."""
    return sha256(f"timeline {who}".encode()).hexdigest()[:20] if who else ""


def shown(steps: Iterable[Step]) -> list[dict]:
    """For the page of the person it belongs to, who is always the one of the first step."""
    steps = list(steps)
    me = steps[0].who if steps else ""
    return [
        {
            "at": s.at,
            "kind": s.kind,
            "ref": ref(s.who),
            "name": s.name,
            "mine": s.who == me,
            "to_ref": ref(s.to),
            "to": s.to_name,
            "to_me": s.to == me,
            "places": s.places,
            "found": s.found,
            "text": s.text,
            "note": s.note,
            "depth": s.depth,
        }
        for s in steps
    ]
