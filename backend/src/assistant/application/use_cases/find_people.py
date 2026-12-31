"""Finds whose bots a question is for. It only suggests: the orchestrator decides who may ask."""

import difflib
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from assistant.application.ports.requests import (
    OrgDirectory,
    Profile,
    RequestStore,
    Scorer,
)
from assistant.domain.policies.access import MAX_FOUND, MAX_PEOPLE
from assistant.domain.policies.team_chart import Chart, Place

THRESHOLD = 0.5
BATCH = 20  # choices in one request to the scorer
MAX_SUMMARY = 1500  # characters in one choice; a longer team is scored in several
LISTED = 5
log = logging.getLogger("assistant")
CALLED = ("assistant", "assistants", "agent", "agents", "bot", "autobot")  # not part of a name


@dataclass(frozen=True)
class Found:
    people: list[Place] = field(default_factory=list)
    problem: str = ""  # for the user, when it is not clear who is meant
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Team:
    """Everyone of one or more teams, by the chart alone."""

    people: list[Place] = field(default_factory=list)  # each lead, and then those below
    heads: list[Place] = field(default_factory=list)  # whom the user meant: at the top of each
    leads: list[Place] = field(default_factory=list)  # those of `heads` who have a team
    through: dict[str, list[str]] = field(default_factory=dict)  # names of those in between
    problem: str = ""


class FindPeople:
    def __init__(self, org: OrgDirectory, store: RequestStore, scorer: Scorer) -> None:
        self._org = org
        self._store = store
        self._scorer = scorer

    async def anyone(self, person: str) -> bool:
        return bool((await self._org.chart()).below(person))

    async def between(self, person: str, target: str) -> list[Place]:
        """Whom a question to someone further down goes through."""
        return (await self._org.chart()).between(person, target) or []

    async def leads(self, person: str) -> list[Place]:
        """Those below who have somebody below them."""
        chart = await self._org.chart()
        return [p for p in chart.all_below(person) if chart.below(p.user_id)]

    async def team(self, person: str, names: list[str], ids: Sequence[str] = ()) -> Team:
        """Those named and everyone below them, or everyone below the user if nobody was named."""
        chart = await self._org.chart()
        names = [n for n in names if n.strip()]
        heads = chart.below(person)
        if names or ids:
            found = self._named(chart, person, names, ids)
            if found.problem:
                return Team(problem=found.problem)
            heads = found.people
        people = {p.user_id: p for h in heads for p in (h, *chart.all_below(h.user_id))}
        if len(people) > MAX_PEOPLE:
            return Team(
                problem=f"That would be {len(people)} people. I can ask at most {MAX_PEOPLE} for "
                "one question."
            )
        return Team(
            list(people.values()),
            heads,
            [h for h in heads if chart.below(h.user_id)],
            {i: [p.name for p in chart.between(person, i) or []] for i in people},
        )

    async def employees(self) -> dict[str, str]:
        """The identity behind each Employee ID."""
        return await self._org.employees()

    async def below(self, person: str) -> dict[str, Place]:
        """Everyone they may have asked or told something, by ID."""
        return {p.user_id: p for p in (await self._org.chart()).all_below(person)}

    async def __call__(
        self, person: str, question: str, names: list[str], ids: Sequence[str] = ()
    ) -> Found:
        """`ids` are people the user picked, so nobody else can be meant."""
        chart = await self._org.chart()
        names = [n for n in names if n.strip()]
        if names or ids:
            return self._named(chart, person, names, ids)
        return await self._scored(chart, person, question)

    def _named(self, chart: Chart, person: str, names: list[str], ids: Sequence[str]) -> Found:
        everyone = chart.all_below(person)
        people = {p.user_id: p for p in everyone if p.user_id in ids}
        if len(people) < len(set(ids)):
            return Found(problem="Someone you mentioned is not below you on the Team Chart.")
        for name in names:
            found = _matching(everyone, name)
            if not found:
                problem = f"I found nobody called {name} whose assistant you can ask."
                if close := _alike(everyone, name):
                    problem += f" Do you mean {' or '.join(m.name for m in close[:LISTED])}?"
                return Found(problem=problem)
            if len(found) > 1:
                listed = ", ".join(_described(m) for m in found[:LISTED])
                return Found(problem=f"Several people fit {name}: {listed}. Which one do you mean?")
            people[found[0].user_id] = found[0]
        chosen = list(people.values())
        if len(chosen) > MAX_PEOPLE:
            return Found(problem=f"I can ask at most {MAX_PEOPLE} people for one question.")
        return Found(chosen)

    async def _scored(self, chart: Chart, person: str, question: str) -> Found:
        if not self._scorer.configured:
            return Found(problem="Tell me the name of the person whose assistant I should ask.")
        profiles = await self._store.profiles([m.user_id for m in chart.all_below(person)])
        chosen: dict[str, tuple[float, Place]] = {}
        level = chart.below(person)
        try:
            while level:
                branches = await self._fitting(
                    question, {m.user_id: (m, _branch(chart, m, profiles)) for m in level}
                )
                level = []
                # Someone with a team is scored a second time, on their own work alone.
                leads = {
                    m.user_id: (m, _grouped(_work(m, profiles)))
                    for _, m in branches
                    if chart.below(m.user_id)
                }
                own = {m.user_id for _, m in await self._fitting(question, leads)}
                for score, member in branches:
                    if member.user_id not in leads or member.user_id in own:
                        chosen[member.user_id] = score, member
                    if member.user_id in leads:
                        level += chart.below(member.user_id)
        except Exception as error:
            problem = "I could not work out whom to ask. Tell me the name of the person."
            return Found(problem=problem, warnings=[f"Jev could not choose: {error}"])
        best = [m for _, m in sorted(chosen.values(), key=lambda c: -c[0])]
        if not best:
            return Found(problem="I could not tell whose assistant to ask. Who is it about?")
        warnings = []
        if len(best) > MAX_FOUND:
            log.warning("Only %s of %s people who could know were asked", MAX_FOUND, len(best))
            left_out = ", ".join(m.name for m in best[MAX_FOUND:][:LISTED])
            warnings = [f"Only {MAX_FOUND} people were asked. Not asked: {left_out}."]
        return Found(best[:MAX_FOUND], warnings=warnings)

    async def _fitting(
        self, question: str, choices: dict[str, tuple[Place, list[str]]]
    ) -> list[tuple[float, Place]]:
        """One who is described in several groups fits as well as the best of them."""
        best: dict[str, float] = {}
        listed = [(m, about) for m, groups in choices.values() for about in groups]
        for start in range(0, len(listed), BATCH):
            batch = {f"person_{i}": c for i, c in enumerate(listed[start : start + BATCH])}
            # Neither names nor addresses go to the scorer: it is another company's service.
            scores = await self._scorer.score(
                question,
                {
                    key: "Would this person's work, or that of their team, help answer the "
                    f"question? {about}"
                    for key, (_, about) in batch.items()
                },
            )
            for key, (member, _) in batch.items():
                best[member.user_id] = max(scores[key], best.get(member.user_id, 0))
        return [(best[i], m) for i, (m, _) in choices.items() if best.get(i, 0) >= THRESHOLD]


def _branch(chart: Chart, member: Place, profiles: dict[str, Profile]) -> list[str]:
    """Covers their team too, or those further down would never be found. Each role and project
    is named once, however many people share it."""
    people = [member, *chart.all_below(member.user_id)]
    return _grouped([part for m in people for part in _work(m, profiles)])


def _work(member: Place, profiles: dict[str, Profile]) -> list[str]:
    profile = profiles.get(member.user_id)
    projects = [f"Project: {name}" for name in profile.projects] if profile else []
    return [part for part in (member.described_as, *projects) if part]


def _grouped(parts: list[str]) -> list[str]:
    """Without repeats, in groups small enough to be scored whole. Nothing is left out."""
    groups = [""]
    for part in dict.fromkeys(parts):
        if len(part) > MAX_SUMMARY:
            log.warning("A description was shortened from %s characters", len(part))
            part = part[:MAX_SUMMARY]
        if groups[-1] and len(groups[-1]) + len(part) + 2 > MAX_SUMMARY:
            groups.append("")
        groups[-1] = f"{groups[-1]}. {part}" if groups[-1] else part
    return groups


def _described(member: Place) -> str:
    return f"{member.name} ({member.described_as})"


def _words(name: str) -> list[str]:
    return re.findall(r"\w+", re.sub(r"['’`]s\b", "", name.lower()))


def _name_alone(name: str) -> list[str]:
    """“Ravi's Assitant” is Ravi: what somebody calls the assistant is not a name."""
    return [w for w in _words(name) if not difflib.get_close_matches(w, CALLED, 1, 0.85)]


def _matching(everyone: list[Place], name: str) -> list[Place]:
    for wanted in (_words(name), _name_alone(name)):
        whole = [m for m in everyone if _words(m.name) == wanted]
        parts = [m for m in everyone if wanted and set(wanted) <= set(_words(m.name))]
        if whole or parts:
            return whole or parts
    return []


def _alike(everyone: list[Place], name: str) -> list[Place]:
    """Only to ask the user, never to choose: a similar name can be somebody else's."""
    wanted = _name_alone(name)
    return [
        m
        for m in everyone
        if wanted and all(difflib.get_close_matches(w, _words(m.name), 1, 0.75) for w in wanted)
    ]
