"""Whether a plan can do what it says is wanted. Plain code: no model judges a model here.

A plan that says "the user wants this sent" and gives nobody the job used to go through, and the
user was told in our own words that no finding covered it. The supervisor now gets the plan back
once, with what is wrong. If that does not help, the user is told by code what was not done.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Protocol

UNUSABLE = "It could not be read, or it named a specialist that is not on the list."
NO_CHANGE = """The user wants something changed or sent, but none of the specialists who can do that
  was assigned: {who}."""
NO_ONE_FOR = "{what} needs the {who} specialist, and it was not assigned."
NO_STEPS = "A playbook was chosen, but nobody was assigned any of its steps."
NOTHING = """Nobody was assigned, and nothing else was planned. That is right only for a greeting,
  thanks, something this chat already answers, or a yes to what waits on a card: then leave it so.
  If the user wants something looked up, changed or sent, assign the specialist for it."""

AGAIN = """

You already made a plan for this message, and it cannot be used as it is:
- {problem}
Make the whole plan again, by the same rules. Do not add anything the user did not ask for."""

NOT_DONE = (
    "I have not done this: I could not work out where, or with what exactly. Nothing was changed, "
    "sent or prepared for it. Please tell me once more, with the place (such as Teams, mail or the "
    "ERP) and the exact name of the person, group or record."
)


class Planned(Protocol):
    """What is read of a `Plan`."""

    assignments: list
    needs_followup: bool
    playbook: str
    memory: list
    wants_action: bool
    change_now: bool
    follow_up: str
    people: list
    contact: list


@dataclass(frozen=True)
class Gap:
    problem: str  # for the supervisor
    blocks: bool = True  # the request cannot be carried out like this; otherwise only odd


def gap(
    plan: Planned,
    offered: Collection[str],
    changers: Collection[str],
    done: Collection[str] = (),
    changing: bool = False,
    first: bool = True,
    can_change: bool = False,
) -> Gap | None:
    """What the plan leaves out, if anything.

    `offered`: the specialists it could choose. `changers`: those who can change something.
    `done`: those who already ran. `changing`: whether an earlier round settled that a change is
    wanted. Only what a specialist on offer could close is a gap.
    """
    assigned = {item.specialist for item in plan.assignments}
    if not first:
        if changing and not assigned & set(changers) and not set(done) & set(changers):
            return _change(changers, offered)
        return None
    if plan.follow_up == "schedule":  # it runs later, so nothing is to be done now
        return None
    if plan.needs_followup and assigned:  # the rest is assigned once the findings are there
        return None
    if plan.change_now and not plan.memory and not assigned & set(changers):
        if found := _change(changers, offered):
            return found
    needed: Mapping[str, tuple[bool, str]] = {
        "An approval or rejection": (plan.wants_action, "task"),
        "Asking people in Teams": (plan.follow_up == "ask", "communication"),
        "Watching a record": (plan.follow_up == "watch", "task"),
    }
    for what, (wanted, who) in needed.items():
        if wanted and who in offered and who not in assigned:
            return Gap(NO_ONE_FOR.format(what=what, who=who))
    if assigned or plan.people or plan.contact or plan.memory or plan.follow_up:
        return None
    if plan.playbook:
        return Gap(NO_STEPS)
    if can_change or plan.needs_followup:
        return Gap(NOTHING, blocks=False)
    return None


def _change(changers: Collection[str], offered: Collection[str]) -> Gap | None:
    who = [name for name in offered if name in changers]
    return Gap(NO_CHANGE.format(who=", ".join(who))) if who else None
