"""The team chart in a local JSON file, until it moves to a database."""

import json
from pathlib import Path

from assistant.domain.errors import DomainError
from assistant.domain.policies.access import Relation
from assistant.domain.policies.team_chart import Chart, as_tree, check, managers

# Made-up people: a manager, four TLs and three members in each team. For now the chart is built
# from these only, and no real user data is read.
_TLS = [f"tl{n}@example.com" for n in range(1, 5)]
_MEMBERS = [f"member{n:02}@example.com" for n in range(1, 13)]
MANAGER = "manager@example.com"
TEST_USERS = (
    {MANAGER: "Manager"}
    | {email: f"TL {n}" for n, email in enumerate(_TLS, 1)}
    | {email: f"Member {n:02}" for n, email in enumerate(_MEMBERS, 1)}
)
SAMPLE = Chart(
    [MANAGER],
    {tl: MANAGER for tl in _TLS} | {email: _TLS[i // 3] for i, email in enumerate(_MEMBERS)},
)


class TeamChart:
    def __init__(self, path: Path) -> None:
        self._path = path

    def _read(self) -> dict:
        try:
            return json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def _write(self, chart: Chart) -> None:
        saved = {
            "teams": as_tree(chart),  # for reading; tops and links are what is loaded
            "tops": chart.tops,
            "links": chart.links,
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        draft = self._path.with_suffix(".tmp")
        draft.write_text(json.dumps(saved, indent=2), encoding="utf-8")
        draft.replace(self._path)  # never a half-written chart

    def chart(self) -> Chart:
        """The saved chart, or the sample one when there is none that fits these people."""
        saved = self._read()
        if "tops" not in saved:
            return SAMPLE
        chart = Chart(saved["tops"], saved.get("links", {}))
        try:
            check(chart, set(TEST_USERS))
        except DomainError:
            return SAMPLE  # saved by an earlier version, with other people or levels
        return chart

    def reset(self) -> None:
        self._write(SAMPLE)

    def save(self, chart: Chart) -> None:
        check(chart, set(TEST_USERS))
        self._write(chart)

    def relation(self, requester: str, owner: str) -> Relation | None:
        """For the rules on what one person's bot may ask about another."""
        chart = self.chart()
        if requester in managers(chart, owner):
            return Relation.ABOVE
        if owner in managers(chart, requester):
            return Relation.BELOW
        return None
