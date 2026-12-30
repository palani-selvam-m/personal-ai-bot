"""Finds whose bots a question is for. It only suggests: the orchestrator decides who may ask."""

import re
from dataclasses import dataclass, field

from assistant.application.ports.requests import (
    OrgDirectory,
    Profile,
    RequestStore,
    Scorer,
)
from assistant.domain.policies.access import MAX_PEOPLE
from assistant.domain.policies.team_chart import Chart, Place

THRESHOLD = 0.5
BATCH = 20  # choices in one request to the scorer
MAX_SUMMARY = 1500  # characters
LISTED = 5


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

    async def __call__(self, person: str, question: str, names: list[str]) -> Found:
        chart = await self._org.chart()
        names = [n for n in names if n.strip()]
        if names:
            return self._named(chart, person, names)
        return await self._scored(chart, person, question)

    def _named(self, chart: Chart, person: str, names: list[str]) -> Found:
        everyone = _reachable(chart, person)
        people: dict[str, Place] = {}
        for name in names:
            found = _matching(everyone, name)
            if not found:
                return Found(problem=f"I found nobody called {name} whose assistant you can ask.")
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
        profiles = await self._store.profiles([m.user_id for m in _reachable(chart, person)])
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
        if len(best) > MAX_PEOPLE:
            left_out = ", ".join(m.name for m in best[MAX_PEOPLE:][:LISTED])
            warnings = [f"Only {MAX_PEOPLE} people were asked. Not asked: {left_out}."]
        return Found(best[:MAX_PEOPLE], warnings=warnings)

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


def _reachable(chart: Chart, person: str) -> list[Place]:
    """Everyone below, through every level."""
    found: dict[str, Place] = {}
    todo = chart.below(person)
    while todo:
        member = todo.pop(0)
        if member.user_id not in found:
            found[member.user_id] = member
            todo += chart.below(member.user_id)
    return list(found.values())


def _branch(chart: Chart, member: Place, profiles: dict[str, Profile]) -> str:
    """Covers their team too, or those further down would never be found."""
    parts = [_summary(m, profiles) for m in [member, *_reachable(chart, member.user_id)]]
    return " | ".join(dict.fromkeys(parts))[:MAX_SUMMARY]


def _summary(member: Place, profiles: dict[str, Profile]) -> str:
    profile = profiles.get(member.user_id)
    projects = f"Projects: {', '.join(profile.projects)}" if profile and profile.projects else ""
    return ". ".join(part for part in (member.described_as, projects) if part)


def _described(member: Place) -> str:
    return f"{member.name} ({member.described_as})"


def _matching(everyone: list[Place], name: str) -> list[Place]:
    wanted = re.findall(r"\w+", name.lower())

    def words(member: Place) -> list[str]:
        return re.findall(r"\w+", member.name.lower())

    whole = [m for m in everyone if words(m) == wanted]
    parts = [m for m in everyone if wanted and set(wanted) <= set(words(m))]
    return whole or parts
