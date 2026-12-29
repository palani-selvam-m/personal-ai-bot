"""A sample hierarchy for building and testing, until ERP supplies the real one."""

from assistant.domain.policies.access import Relation

# (person, reports to)
REPORTS_TO = [
    ("tl1@example.com", "manager@example.com"),
    ("tl2@example.com", "manager@example.com"),
    ("member1@example.com", "tl1@example.com"),
    ("member2@example.com", "tl2@example.com"),
]


class SampleDirectory:
    def __init__(self, reports_to: list[tuple[str, str]] = REPORTS_TO) -> None:
        self._links = reports_to

    def relation(self, requester: str, owner: str) -> Relation | None:
        if requester in self._managers(owner):
            return Relation.ABOVE
        if owner in self._managers(requester):
            return Relation.BELOW
        return None

    def _managers(self, person: str) -> set[str]:
        """Everyone above, through every level."""
        found: set[str] = set()
        todo = [person]
        while todo:
            current = todo.pop()
            for member, manager in self._links:
                if member == current and manager not in found:
                    found.add(manager)
                    todo.append(manager)
        return found
