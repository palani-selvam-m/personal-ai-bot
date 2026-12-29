"""Who works for whom, from a file. For trying things out, until the admin panel supplies it.

See org.example.json. The file is read again whenever it changes.
"""

import json
import logging
from pathlib import Path

from assistant.application.ports.requests import Member
from assistant.domain.policies.access import Relation


class FileDirectory:
    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._read_at = 0.0
        self._people: dict[str, Member] = {}
        self._reports: dict[str, str] = {}  # person -> who they report to
        self._links: set[tuple[str, str]] = set()  # (who may ask, whom)

    def relation(self, requester: str, owner: str) -> Relation | None:
        self._refresh()
        if requester == owner or requester not in self._people or owner not in self._people:
            return None
        if requester in self._managers(owner):
            return Relation.ABOVE
        if (requester, owner) in self._links:
            return Relation.LINKED
        if owner in self._managers(requester):
            return Relation.BELOW
        return None

    def below(self, person: str) -> list[Member]:
        self._refresh()
        found = [m for m, manager in self._reports.items() if manager == person]
        found += [to for who, to in sorted(self._links) if who == person and to not in found]
        return [self._people[email] for email in found if email in self._people]

    def _managers(self, person: str) -> set[str]:
        """Everyone above, through every level."""
        found: set[str] = set()
        while (person := self._reports.get(person, "")) and person not in found:
            found.add(person)
        return found

    def _refresh(self) -> None:
        if not self._path or not self._path.is_file():
            self._people, self._reports, self._links, self._read_at = {}, {}, set(), 0.0
            return
        changed = self._path.stat().st_mtime
        if changed == self._read_at:
            return
        # A file that cannot be read stops every request, rather than leaving old rules in place.
        self._people, self._reports, self._links, self._read_at = {}, {}, set(), 0.0
        try:
            data = json.loads(self._path.read_text(encoding="utf-8-sig"))
            people = {
                _email(p["email"]): Member(_email(p["email"]), p["name"], p.get("role", ""))
                for p in data["people"]
            }
            reports = {
                _email(p["email"]): _email(p["reports_to"])
                for p in data["people"]
                if p.get("reports_to")
            }
            links = {(_email(x["from"]), _email(x["to"])) for x in data.get("links", [])}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            logging.getLogger("assistant").warning("The hierarchy file is not valid: %s", error)
            return
        self._people, self._reports, self._links = people, reports, links
        self._read_at = changed


def _email(value: str) -> str:
    return value.strip().lower()
