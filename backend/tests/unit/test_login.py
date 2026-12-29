import sqlite3
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from assistant.config import Settings
from assistant.container import build_container
from assistant.interfaces.http.app import create_app

SIGNED_OUT = {"enabled": True, "email": None, "setup_done": False}
SIGNED_IN = {"enabled": True, "email": "tl@example.com", "setup_done": False}
ONBOARDING_OFF = {"enabled": False, "email": None, "setup_done": False}
GOOGLE = {"google_client_id": "id", "google_client_secret": "secret"}


def make(tmp_path, **values):
    values = {"onboarding_enabled": True, **GOOGLE, **values}
    container = build_container(Settings(_env_file=None, data_dir=tmp_path, **values))
    app = create_app(container)
    client = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5000))
    return container, client


def sign_in(container, client, email):
    client.cookies.set("tl_session", container.sessions.create(email))


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", "/api/connections"), ("post", "/api/ask"), ("get", "/api/connections/gmail/start")],
)
def test_sign_in_is_required(tmp_path, method, path):
    _, client = make(tmp_path)
    client.cookies.set("tl_session", "forged")
    body = {"json": {"question": "status?"}} if method == "post" else {}
    assert getattr(client, method)(path, **body).status_code == 401
    assert client.get("/api/auth/me").json() == SIGNED_OUT


def test_google_sign_in_creates_a_session(tmp_path, monkeypatch):
    container, client = make(tmp_path)
    start = client.get("/api/auth/google/start", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    monkeypatch.setattr(container.login, "finish", lambda *_: "tl@example.com")

    client.get(
        "/api/connections/gmail/callback",
        params={"state": state, "code": "c"},
        follow_redirects=False,
    )

    assert client.get("/api/auth/me").json() == SIGNED_IN


def test_sign_in_cannot_be_finished_in_another_browser(tmp_path, monkeypatch):
    container, client = make(tmp_path)
    _, state = container.login.start()
    monkeypatch.setattr(container.login, "finish", lambda *_: "attacker@example.com")

    response = client.get(
        "/api/connections/gmail/callback",
        params={"state": state, "code": "c"},
        follow_redirects=False,
    )

    assert "error=" in response.headers["location"]
    assert client.get("/api/auth/me").json() == SIGNED_OUT


def test_the_typed_email_is_only_a_hint_to_google(tmp_path):
    _, client = make(tmp_path)
    start = client.get(
        "/api/auth/google/start", params={"email": "tl@example.com"}, follow_redirects=False
    )
    assert parse_qs(urlsplit(start.headers["location"]).query)["login_hint"] == ["tl@example.com"]
    assert client.get("/api/auth/me").json()["email"] is None


def test_connecting_gmail_records_the_account_chosen_at_google(tmp_path, monkeypatch):
    container, _ = make(tmp_path)
    gmail = container.workspace("tl@example.com").gmail
    query = parse_qs(urlsplit(gmail.authorization_url()).query)
    assert "select_account" in query["prompt"][0]
    state = query["state"][0]
    flow = gmail._pending[state]
    scope = ["https://www.googleapis.com/auth/gmail.readonly"]
    monkeypatch.setattr(flow, "fetch_token", lambda **_: {"scope": scope})
    monkeypatch.setattr(type(flow), "credentials", None)
    monkeypatch.setattr(gmail, "_address", lambda _: "Personal@example.com")
    monkeypatch.setattr(gmail, "_save", lambda _: None)

    gmail.finish(state, "code")

    assert gmail.account == "personal@example.com"


def test_users_do_not_share_tokens(tmp_path):
    container, _ = make(tmp_path)
    first = container.workspace("a@example.com").gmail
    first._tokens.save("gmail", {"token": "t", "refresh_token": "r"})
    assert first.connected
    assert not container.workspace("b@example.com").gmail.connected


def test_users_do_not_share_the_fixed_erp_token(tmp_path):
    container, _ = make(tmp_path, erp_mcp_url="https://erp.example/mcp", erp_mcp_token="shared")
    assert container.workspace("a@example.com").config.erp()["token"] == ""


def test_tools_can_be_chosen_for_a_server_from_env(tmp_path):
    container, client = make(tmp_path, erp_mcp_url="https://erp.example/mcp")
    sign_in(container, client, "a@example.com")
    body = {"allowed": ["get_tasks"]}
    assert client.put("/api/connections/erp/tools", json=body).status_code == 204
    assert container.config.erp()["allowed"] == ["get_tasks"]


def test_teams_belongs_to_one_user(tmp_path):
    script = tmp_path / "index.js"
    script.write_text("")
    container, client = make(tmp_path, teams_mcp_path=str(script))
    container.records.save("teams_owner", {"email": "a@example.com"})

    assert "teams" in container.workspace("a@example.com").mcp.configured
    assert "teams" not in container.workspace("b@example.com").mcp.configured
    sign_in(container, client, "b@example.com")
    assert client.post("/api/connections/teams/login").status_code == 400
    assert client.delete("/api/connections/teams").status_code == 400
    assert container.teams_owner() == "a@example.com"


def test_onboarding_is_off_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("ONBOARDING_ENABLED", raising=False)
    assert Settings(_env_file=None).onboarding_enabled is False


def test_without_onboarding_there_is_no_sign_in(tmp_path):
    _, client = make(tmp_path, onboarding_enabled=False)
    assert client.get("/api/auth/me").json() == ONBOARDING_OFF
    assert client.get("/api/auth/google/start").status_code == 404
    assert client.get("/api/connections").status_code == 200
    start = client.get("/api/connections/gmail/start", follow_redirects=False)
    assert "login_hint" not in start.headers["location"]


def test_sign_in_and_connections_are_kept_in_the_database(tmp_path, monkeypatch):
    container, client = make(tmp_path)
    start = client.get("/api/auth/google/start", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    monkeypatch.setattr(container.login, "finish", lambda *_: "tl@example.com")
    client.get(
        "/api/connections/gmail/callback",
        params={"state": state, "code": "c"},
        follow_redirects=False,
    )
    tokens = container.workspace("tl@example.com").gmail._tokens
    tokens.save("gmail", {"refresh_token": "very-secret"})

    with container.database.connect() as db:
        assert db.execute("SELECT email, provider FROM users").fetchall() == [
            ("tl@example.com", "google")
        ]
    assert b"very-secret" not in (tmp_path / "app.db").read_bytes()

    # A restart keeps the connection.
    again, _ = make(tmp_path)
    assert again.workspace("tl@example.com").gmail.connected


def test_finished_setup_is_remembered_for_any_browser(tmp_path):
    container, client = make(tmp_path)
    sign_in(container, client, "tl@example.com")
    assert client.put("/api/auth/setup", json={}).status_code == 204

    again, other = make(tmp_path)  # a restart, and another browser
    sign_in(again, other, "tl@example.com")
    assert other.get("/api/auth/me").json()["setup_done"] is True


def test_a_database_without_the_new_column_is_upgraded(tmp_path):
    with sqlite3.connect(tmp_path / "app.db") as db:
        db.execute(
            "CREATE TABLE users (email TEXT PRIMARY KEY, provider TEXT NOT NULL, "
            "first_sign_in TEXT NOT NULL, last_sign_in TEXT NOT NULL)"
        )
    db.close()
    container, _ = make(tmp_path)
    container.database.record_sign_in("tl@example.com", "google")
    assert container.database.setup_done("tl@example.com") is False
