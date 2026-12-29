import json

import pytest
from fastapi.testclient import TestClient

from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.policies.access import Relation
from assistant.interfaces.http.app import create_app

A, B = "manager@example.com", "tl1@example.com"
C, D = "member01@example.com", "member02@example.com"
ADMIN = "admin@company.com"


def make(tmp_path, **values):
    settings = Settings(_env_file=None, data_dir=tmp_path, **values)
    container = build_container(settings)
    client = TestClient(create_app(container), base_url="http://localhost", client=("127.0.0.1", 1))
    return container, client


def put(client, tops, links):
    return client.put("/api/admin/chart", json={"tops": tops, "links": links}).status_code


def test_it_starts_with_a_manager_four_tls_and_their_teams(tmp_path):
    _, client = make(tmp_path)
    body = client.get("/api/admin/chart").json()
    manager = body["teams"][0]
    assert (len(body["people"]), manager["role"], len(manager["members"])) == (17, "manager", 4)
    for tl in manager["members"]:
        assert (tl["role"], [m["role"] for m in tl["members"]]) == ("tl", ["employee"] * 3)


def test_the_sample_can_be_restored_and_replaces_an_old_saved_chart(tmp_path):
    (tmp_path / "team_chart.json").write_text(
        '{"tops": ["test.user01@example.com"], "links": {}}', encoding="utf-8"
    )
    _, client = make(tmp_path)
    assert client.get("/api/admin/chart").json()["tops"] == [A]
    put(client, [A], {})
    assert client.delete("/api/admin/chart").status_code == 204
    assert len(client.get("/api/admin/chart").json()["links"]) == 16


def test_the_chart_is_saved_as_nested_json_and_drives_the_request_rules(tmp_path):
    container, client = make(tmp_path)
    assert put(client, [A], {B: A, C: B}) == 204

    saved = json.loads((tmp_path / "team_chart.json").read_text(encoding="utf-8"))
    lead = saved["teams"][0]
    assert (lead["email"], lead["role"]) == (A, "manager")
    assert lead["members"][0]["members"][0] == {"email": C, "role": "employee", "members": []}
    assert container.team_chart.relation(A, C) == Relation.ABOVE
    assert container.team_chart.relation(C, A) == Relation.BELOW
    assert container.bot_requests.check(A, B, "task_status") == "allowed"
    assert container.bot_requests.check(B, A, "task_status") == "denied"


@pytest.mark.parametrize(
    ("tops", "links"),
    [
        ([A], {B: C, C: B}),  # a loop
        ([A], {B: B}),
        ([A], {C: B}),  # B is not on the chart
        ([A], {B: A, C: B, D: C}),  # under a team member
        ([A, B], {B: A}),
        (["stranger@example.com"], {}),
    ],
)
def test_a_wrong_chart_is_refused(tmp_path, tops, links):
    _, client = make(tmp_path)
    assert put(client, tops, links) == 400


def test_with_sign_in_only_an_admin_gets_the_chart(tmp_path):
    container, client = make(tmp_path, onboarding_enabled=True, admin_emails=ADMIN)
    assert client.get("/api/admin/chart").status_code == 401
    client.cookies.set("tl_session", container.sessions.create("someone@company.com"))
    assert client.get("/api/admin/chart").status_code == 403
    assert put(client, [], {}) == 403
    client.cookies.set("tl_session", container.sessions.create(ADMIN))
    assert client.get("/api/admin/chart").status_code == 200
