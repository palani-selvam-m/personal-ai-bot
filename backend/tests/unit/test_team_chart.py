"""Roles and who reports to whom. The storage is checked in integration/test_org_chart.py."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import Relation
from assistant.domain.policies.team_chart import Chart, Place
from assistant.infrastructure.persistence.org_chart import Person
from assistant.interfaces.http.app import create_app
from tests.unit.company import DEV, ELI, ID, KARTHIK, KUMARESAN, MIA, PALANI, Org


@pytest.fixture
def org():
    return Org()


def test_who_is_above_whom(org):
    def relation(requester, owner):
        return org.now.relation(ID.get(requester, requester), ID[owner])

    assert relation(KARTHIK, ELI) is Relation.ABOVE  # through Kumaresan
    assert relation(ELI, KARTHIK) is Relation.BELOW
    assert relation(PALANI, ELI) is None
    assert relation(ELI, DEV) is None
    assert relation(ELI, ELI) is None
    assert relation("stranger", ELI) is None


def test_someone_taken_off_the_chart_leaves_their_team(org):
    org.now = org.now.without(ID[KUMARESAN])
    assert org.now.places[ID[ELI]].reports_to == ""
    assert org.now.relation(ID[KARTHIK], ID[ELI]) is None
    assert org.now.relation(ID[KUMARESAN], ID[ELI]) is None


def test_the_team_of_someone_who_left_moves_up_until_it_is_placed(org):
    org.leaves(KUMARESAN)
    assert {p.name for p in org.now.below(ID[KARTHIK])} == {"Palani M", "Eli Thomas", "Dev Thomas"}
    assert org.now.relation(ID[KARTHIK], ID[ELI]) is Relation.ABOVE
    assert org.now.relation(ID[KUMARESAN], ID[ELI]) is None


@pytest.mark.parametrize(
    ("person", "role", "leader", "why"),
    [
        (KARTHIK, "pm", ELI, "can't report to a Member"),  # would be a loop
        (PALANI, "tl", KUMARESAN, "can't report to a Team Lead"),
        (KUMARESAN, "employee", KARTHIK, "reports to this person"),  # has a team
        (ELI, "boss", KUMARESAN, "no such role"),
        (ELI, "employee", ELI, "themselves"),
    ],
)
def test_a_place_that_cannot_be_is_refused(org, person, role, leader, why):
    with pytest.raises(DomainError, match=why):
        org.put(person, role, leader)


def test_levels_can_be_skipped_and_the_top_can_be_anyone():
    chart = Chart().placed(Place("a", "A", "tl")).placed(Place("b", "B", "ceo"))
    chart = chart.placed(Place("a", "A", "tl", "b"))
    assert [p.user_id for p in chart.below("b")] == ["a"]
    with pytest.raises(DomainError, match="not on the chart"):
        chart.placed(Place("c", "C", "employee", "nobody"))


def test_a_loop_made_by_hand_in_the_database_does_no_harm():
    chart = Chart({"a": Place("a", "A", "tl", "b"), "b": Place("b", "B", "tl", "a")})
    assert chart.relation("a", "c") is None
    assert [p.user_id for p in chart.below("a")] == ["b"]


# The page's API


class Saved:
    """In place of the storage: keeps what it was told."""

    configured = True

    def __init__(self):
        self.told = []

    async def chart(self):
        return Chart()

    async def people(self):
        return [Person(ID[ELI], "Eli Thomas", "E-1", "Designer", True, "", "")]

    async def place(self, by, user_id, role, reports_to):
        self.told.append((by, user_id, role, reports_to))

    async def remove(self, by, user_id):
        self.told.append((by, user_id))


@pytest.fixture
def make(tmp_path, vault):
    def make(user=None, **values):
        values = {"onboarding_enabled": True, **values}
        container = build_container(Settings(_env_file=None, data_dir=tmp_path, **values))
        container.org = make.org = Saved()
        client = TestClient(
            create_app(container), base_url="http://localhost", client=("127.0.0.1", 1)
        )
        if user:
            client.cookies.set("tl_session", container.sessions.create(vault.join(user)))
        return client

    return make


def test_whoever_changes_it_is_known_by_their_sign_in(make):
    client = make(MIA)
    body = client.get("/api/admin/chart").json()
    assert [r["name"] for r in body["roles"]] == ["CEO", "SPM", "PM", "Team Lead", "Member"]
    assert body["people"][0]["employee_id"] == "E-1" and "@" not in str(body)

    address = f"/api/admin/chart/{ID[ELI]}"
    place = {"role": "employee", "reports_to": ID[PALANI], "by": ID[KARTHIK]}
    assert client.put(address, json=place).status_code == 204
    assert client.put(address, json={"role": "tl"}).status_code == 204
    assert client.delete(address).status_code == 204
    me = str(UUID(ID[MIA]))
    assert make.org.told == [
        (me, ID[ELI], "employee", ID[PALANI]),
        (me, ID[ELI], "tl", ""),
        (me, ID[ELI]),
    ]
    assert client.put("/api/admin/chart/eli", json={"role": "tl"}).status_code == 422


def test_it_needs_a_confirmed_sign_in(make, vault):
    address = f"/api/admin/chart/{ID[ELI]}"
    client = make()
    for reply in (client.get("/api/admin/chart"), client.put(address, json={"role": "tl"})):
        assert reply.status_code == 401
    client = make(MIA)
    vault.end(ID[MIA], active=True)  # the ERP has to confirm them again
    assert client.get("/api/admin/chart").status_code == 401
    assert client.delete(address).status_code == 401
    assert make.org.told == []


def test_it_is_open_to_all_until_admins_are_named(make):
    assert make(ELI).get("/api/auth/me").json()["may_edit_chart"] is True
    named = {"admin_emails": f" {KARTHIK.upper()}, "}
    eli = make(ELI, **named)
    assert eli.get("/api/auth/me").json()["may_edit_chart"] is False
    assert eli.get("/api/admin/chart").status_code == 403
    assert eli.delete(f"/api/admin/chart/{ID[ELI]}").status_code == 403
    assert make.org.told == []
    assert make(KARTHIK, **named).get("/api/admin/chart").status_code == 200


def test_it_is_closed_to_other_computers_and_off_without_sign_in(make):
    away = make(MIA).get("/api/admin/chart", headers={"x-forwarded-for": "1.2.3.4"})
    assert away.status_code == 403
    single = make(onboarding_enabled=False)
    body = single.get("/api/admin/chart").json()
    assert (body["configured"], body["people"]) == (False, [])
    assert single.delete(f"/api/admin/chart/{ID[ELI]}").status_code == 404
