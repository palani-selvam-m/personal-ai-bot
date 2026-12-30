"""Finds whose bots a question is for. It only suggests: the orchestrator decides who may ask."""

import difflib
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
MAX_SUMMARY = 1500  # characters
LISTED = 5
CALLED = ("assistant", "assistants", "agent", "agents", "bot", "autobot")  # not part of a name


@dataclass(frozen=True)
class Found:
    people: list[Place] = field(default_factory=list)
    problem: str = ""  # for the user, when it is not clear who is meant
    warnings: list[str] = field(default_factory=list)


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
                    m.user_id: (m, _summary(m, profiles))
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
            left_out = ", ".join(m.name for m in best[MAX_FOUND:][:LISTED])
            warnings = [f"Only {MAX_FOUND} people were asked. Not asked: {left_out}."]
        return Found(best[:MAX_FOUND], warnings=warnings)

    async def _fitting(
        self, question: str, choices: dict[str, tuple[Place, str]]
    ) -> list[tuple[float, Place]]:
        found = []
        listed = list(choices.values())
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
            found += [(scores[key], m) for key, (m, _) in batch.items() if scores[key] >= THRESHOLD]
        return found


def _branch(chart: Chart, member: Place, profiles: dict[str, Profile]) -> str:
    """Covers their team too, or those further down would never be found."""
    parts = [_summary(m, profiles) for m in [member, *chart.all_below(member.user_id)]]
    return " | ".join(dict.fromkeys(parts))[:MAX_SUMMARY]


def _summary(member: Place, profiles: dict[str, Profile]) -> str:
    profile = profiles.get(member.user_id)
    projects = f"Projects: {', '.join(profile.projects)}" if profile and profile.projects else ""
    return ". ".join(part for part in (member.described_as, projects) if part)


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
