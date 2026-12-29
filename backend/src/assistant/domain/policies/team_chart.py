"""The team chart an admin draws: managers, the TLs under them, and each TL's team."""

from dataclasses import dataclass, field

from assistant.domain.errors import DomainError

# A person's role is their level on the chart.
LEVELS = ("manager", "tl", "employee")


@dataclass(frozen=True)
class Chart:
    tops: list[str] = field(default_factory=list)  # managers: nobody above them
    links: dict[str, str] = field(default_factory=dict)  # member -> who they report to


def managers(chart: Chart, person: str) -> list[str]:
    """Everyone above, nearest first."""
    found: list[str] = []
    while (person := chart.links.get(person)) and person not in found:
        found.append(person)
    return found


def check(chart: Chart, people: set[str]) -> None:
    placed = set(chart.tops) | set(chart.links) | set(chart.links.values())
    if unknown := placed - people:
        raise DomainError(f"Unknown person: {sorted(unknown)[0]}")
    if both := set(chart.tops) & set(chart.links):
        raise DomainError(f"{sorted(both)[0]} cannot lead the chart and report to someone.")
    for member in chart.links:
        above = managers(chart, member)
        if member in above:
            raise DomainError("That would make a reporting loop.")
        if above[-1] not in chart.tops:
            raise DomainError(f"{above[-1]} is not on the chart.")
        if len(above) >= len(LEVELS):
            raise DomainError("A team member cannot have people under them.")


def as_tree(chart: Chart) -> list[dict]:
    """The chart as nested JSON: managers, then TLs, then team members."""

    def node(email: str, level: int) -> dict:
        members = [node(m, level + 1) for m, above in chart.links.items() if above == email]
        return {"email": email, "role": LEVELS[level], "members": members}

    return [node(email, 0) for email in chart.tops]
