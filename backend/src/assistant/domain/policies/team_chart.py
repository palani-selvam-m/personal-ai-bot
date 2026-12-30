"""The team chart: everyone's role and who they report to. It is drawn on the page.

People are known by the ID of their identity.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from assistant.domain.errors import DomainError
from assistant.domain.policies.access import MAY_ASK_DIRECTLY, Relation

# Highest first. Whoever is above someone has a higher role, so there can be no loops.
ROLES = {"ceo": "CEO", "spm": "SPM", "pm": "PM", "tl": "Team Lead", "employee": "Member"}
_RANK = {role: i for i, role in enumerate(ROLES)}


@dataclass(frozen=True)
class Place:
    user_id: str
    name: str
    role: str
    reports_to: str = ""  # nobody, when empty
    title: str = ""  # what the ERP calls their job
    active: bool = True

    @property
    def described_as(self) -> str:
        return self.title or ROLES[self.role]


@dataclass(frozen=True)
class Chart:
    places: Mapping[str, Place] = field(default_factory=dict)

    def relation(self, requester: str, owner: str) -> Relation | None:
        """None when either is not on the chart, or no longer works here."""
        if requester == owner or not (self._works(requester) and self._works(owner)):
            return None
        if requester in self._above(owner):
            return Relation.ABOVE
        if owner in self._above(requester):
            return Relation.BELOW
        return None

    def below(self, person: str) -> list[Place]:
        """Those one step below. Where one of them has left, their team takes their place."""
        found: list[Place] = []
        seen, todo = {person}, [person]
        while todo:
            leader = todo.pop(0)
            for place in self.places.values():
                if place.reports_to == leader and place.user_id not in seen:
                    seen.add(place.user_id)
                    if place.active:
                        found.append(place)
                    else:
                        todo.append(place.user_id)
        return found

    def all_below(self, person: str) -> list[Place]:
        """Everyone below, through every level."""
        found: dict[str, Place] = {}
        todo = self.below(person)
        while todo:
            member = todo.pop(0)
            if member.user_id not in found:
                found[member.user_id] = member
                todo += self.below(member.user_id)
        return list(found.values())

    def leader(self, person: str) -> Place | None:
        """The next one above who still works here."""
        seen = {person}
        while (place := self.places.get(person)) and place.reports_to not in {"", *seen}:
            person = place.reports_to
            seen.add(person)
            if self._works(person):
                return self.places[person]
        return None

    def between(self, person: str, target: str) -> list[Place] | None:
        """Those between someone and a person further down, from the top. None if they are not
        below. A question to `target` goes through each of them."""
        if self.relation(person, target) is not Relation.ABOVE:
            return None
        found: list[Place] = []
        place = self.leader(target)
        while place and place.user_id != person:
            found.insert(0, place)
            place = self.leader(place.user_id)
        return found

    def is_next(self, one: str, other: str) -> bool:
        """Whether they are one step apart, whichever is above. Only then may their bots talk."""
        return [] in (self.between(one, other), self.between(other, one))

    def first_step(self, person: str, target: str) -> Place | None:
        """Whose bot to ask in order to reach someone further down."""
        between = self.between(person, target)
        if between is None:
            return None
        return between[0] if between else self.places[target]

    def may_ask_directly(self, person: str, target: str) -> bool:
        """Whether they may skip those in between, once they click for it."""
        place = self.places.get(person)
        return bool(place and place.role in MAY_ASK_DIRECTLY and self.between(person, target))

    def placed(self, place: Place) -> "Chart":
        """The chart with this person there, or an error that says why that cannot be."""
        if place.role not in ROLES:
            raise DomainError("There is no such role.")
        if place.reports_to == place.user_id:
            raise DomainError("Nobody can report to themselves.")
        if place.reports_to:
            leader = self.places.get(place.reports_to)
            if leader is None:
                raise DomainError("The person above is not on the chart.")
            if _RANK[leader.role] >= _RANK[place.role]:
                raise DomainError(
                    f"A {ROLES[place.role]} cannot report to a {ROLES[leader.role]}. "
                    "Whoever is above needs a higher role."
                )
        for other in self.places.values():
            if other.reports_to == place.user_id and _RANK[other.role] <= _RANK[place.role]:
                raise DomainError(
                    f"{other.name} reports to them and is a {ROLES[other.role]}, so they need a "
                    "higher role than that. Move the team first."
                )
        return Chart({**self.places, place.user_id: place})

    def without(self, person: str) -> "Chart":
        """Their team stays, with nobody above it."""
        return Chart(
            {
                user_id: replace(p, reports_to="") if p.reports_to == person else p
                for user_id, p in self.places.items()
                if user_id != person
            }
        )

    def _works(self, person: str) -> bool:
        place = self.places.get(person)
        return bool(place and place.active)

    def _above(self, person: str) -> set[str]:
        """Everyone above, through every level."""
        found: set[str] = set()
        while (place := self.places.get(person)) and place.reports_to not in {"", *found}:
            person = place.reports_to
            found.add(person)
        return found
