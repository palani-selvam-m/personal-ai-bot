"""Finds whose bots a question is for. It only suggests: the orchestrator decides who may ask."""

import re
from dataclasses import dataclass, field

from assistant.application.ports.requests import (
    Member,
    OrgDirectory,
    Profile,
    RequestStore,
    Scorer,
)
from assistant.domain.policies.access import MAX_PEOPLE

THRESHOLD = 0.5
BATCH = 20  # choices in one request to the scorer
MAX_SUMMARY = 1500  # characters
LISTED = 5


@dataclass(frozen=True)
class Found:
    people: list[Member] = field(default_factory=list)
    problem: str = ""  # for the user, when it is not clear who is meant
    warnings: list[str] = field(default_factory=list)


class FindPeople:
    def __init__(self, org: OrgDirectory, store: RequestStore, scorer: Scorer) -> None:
        self._org = org
        self._store = store
        self._scorer = scorer

    def anyone(self, person: str) -> bool:
        return bool(self._org.below(person))

    async def __call__(self, person: str, question: str, names: list[str]) -> Found:
        names = [n for n in names if n.strip()]
        return self._named(person, names) if names else await self._scored(person, question)

    def _named(self, person: str, names: list[str]) -> Found:
        everyone = self._reachable(person)
        people: dict[str, Member] = {}
        for name in names:
            found = _matching(everyone, name)
            if not found:
                return Found(problem=f"I found nobody called {name} whose assistant you can ask.")
            if len(found) > 1:
                listed = ", ".join(_described(m) for m in found[:LISTED])
                return Found(problem=f"Several people fit {name}: {listed}. Which one do you mean?")
            people[found[0].email] = found[0]
        chosen = list(people.values())
        if len(chosen) > MAX_PEOPLE:
            return Found(problem=f"I can ask at most {MAX_PEOPLE} people for one question.")
        return Found(chosen)

    async def _scored(self, person: str, question: str) -> Found:
        if not self._scorer.configured:
            return Found(problem="Tell me the name of the person whose assistant I should ask.")
        everyone = self._reachable(person)
        allowed = {m.email for m in everyone}
        profiles = await self._store.profiles(allowed)
        chosen: dict[str, tuple[float, Member]] = {}
        seen = {person}
        level = self._org.below(person)
        try:
            while level:
                level = [m for m in level if m.email in allowed and m.email not in seen]
                seen |= {m.email for m in level}
                branches = await self._fitting(
                    question, {m.email: (m, self._branch(m, profiles)) for m in level}
                )
                level = []
                # Someone with a team is scored a second time, on their own work alone.
                leads = {
                    m.email: (m, _summary(m, profiles))
                    for _, m in branches
                    if self._org.below(m.email)
                }
                own = {m.email for _, m in await self._fitting(question, leads)}
                for score, member in branches:
                    if member.email not in leads or member.email in own:
                        chosen[member.email] = score, member
                    if member.email in leads:
                        level += self._org.below(member.email)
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
        self, question: str, choices: dict[str, tuple[Member, str]]
    ) -> list[tuple[float, Member]]:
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

    def _branch(self, member: Member, profiles: dict[str, Profile]) -> str:
        """Covers their team too, or those further down would never be found."""
        parts = [_summary(member, profiles)]
        parts += [_summary(m, profiles) for m in self._reachable(member.email)]
        return " | ".join(dict.fromkeys(p for p in parts if p))[:MAX_SUMMARY]

    def _reachable(self, person: str) -> list[Member]:
        found: dict[str, Member] = {}
        todo = self._org.below(person)
        while todo:
            member = todo.pop(0)
            if member.email == person or member.email in found:
                continue
            if self._org.relation(person, member.email) is None:
                continue  # linked to someone below, which does not make them this person's
            found[member.email] = member
            todo += self._org.below(member.email)
        return list(found.values())


def _summary(member: Member, profiles: dict[str, Profile]) -> str:
    profile = profiles.get(member.email)
    role = member.role or (profile.role if profile else "")
    projects = f"Projects: {', '.join(profile.projects)}" if profile and profile.projects else ""
    return ". ".join(part for part in (role, projects) if part)


def _described(member: Member) -> str:
    return f"{member.name} ({member.role})" if member.role else member.name


def _matching(everyone: list[Member], name: str) -> list[Member]:
    wanted = re.findall(r"\w+", name.lower())

    def words(member: Member) -> list[str]:
        return re.findall(r"\w+", member.name.lower())

    whole = [m for m in everyone if words(m) == wanted]
    parts = [m for m in everyone if wanted and set(wanted) <= set(words(m))]
    return whole or parts
