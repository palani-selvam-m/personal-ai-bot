import json
from urllib.parse import parse_qs, urlsplit

import httplib2
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from googleapiclient.http import HttpMockSequence

from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.entities.identity import Login
from assistant.domain.errors import DomainError
from assistant.infrastructure.sources import gmail as gmail_module
from assistant.interfaces.http.app import create_app

SIGNED_OUT = {
    "enabled": True,
    "microsoft": False,
    "step": "sign_in",
    "email": None,
    "name": "",
    "employee_id": "",
    "logins": [],
    "setup_done": False,
    "may_edit_chart": False,
    "may_see_activity": False,
    "role": "",
    "company": "",
    "desktop_app": False,
}
ONBOARDING_OFF = {**SIGNED_OUT, "enabled": False, "step": "ready"}
GOOGLE = {"google_client_id": "id", "google_client_secret": "secret"}


def make(tmp_path, **values):
    values = {"onboarding_enabled": True, **GOOGLE, **values}
    container = build_container(Settings(_env_file=None, data_dir=tmp_path, **values))
    app = create_app(container)
    client = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5000))
    return container, client


def sign_in(container, client, email):
    client.cookies.set("tl_session", container.sessions.create(container.vault.join(email)))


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


def test_sign_in_cannot_be_finished_in_another_browser(tmp_path, monkeypatch):
    container, client = make(tmp_path)
    _, state = container.login.start()
    attacker = Login("google", "g", "attacker@example.com")
    monkeypatch.setattr(container.login, "finish", lambda *_: attacker)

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
    gmail = container.workspace(container.vault.join("tl@example.com")).gmail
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
    first = container.workspace(container.vault.join("a@example.com")).gmail
    first._tokens.save("gmail", {"token": "t", "refresh_token": "r"})
    assert first.connected
    assert not container.workspace(container.vault.join("b@example.com")).gmail.connected


def test_users_do_not_share_the_fixed_erp_token(tmp_path):
    container, _ = make(tmp_path, erp_mcp_url="https://erp.example/mcp", erp_mcp_token="shared")
    assert container.workspace(container.vault.join("a@example.com")).config.erp()["token"] == ""


def test_tools_can_be_chosen_for_a_server_from_env(tmp_path):
    container, client = make(tmp_path, erp_mcp_url="https://erp.example/mcp")
    sign_in(container, client, "a@example.com")
    body = {"allowed": ["get_tasks"]}
    assert client.put("/api/connections/erp/tools", json=body).status_code == 204
    chosen = [
        container.workspace(container.vault.join(e)).config.erp()["allowed"]
        for e in ("a@example.com", "b@example.com")
    ]
    assert chosen == [["get_tasks"], []]  # a choice of their own
    assert container.config.erp()["allowed"] == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PUT", "erp", {"url": "https://false-erp.example/mcp"}),
        ("DELETE", "erp", None),
        ("PUT", "gmail/config", {"client_id": "x", "client_secret": "y"}),
    ],
)
def test_nobody_can_change_what_everyone_uses(tmp_path, method, path, body):
    container, client = make(tmp_path, erp_mcp_url="https://erp.example/mcp")
    sign_in(container, client, "a@example.com")
    before = container.config.erp(), container.config.google()
    response = client.request(method, f"/api/connections/{path}", json=body)
    assert response.status_code == 400 and ".env" in response.json()["detail"]
    assert (container.config.erp(), container.config.google()) == before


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


def test_connections_are_kept_encrypted_and_survive_a_restart(tmp_path, vault):
    user = vault.join("tl@example.com")
    container, _ = make(tmp_path)
    container.workspace(user).gmail._tokens.save("gmail", {"refresh_token": "very-secret"})
    assert "very-secret" not in vault.values[user, "gmail"]
    assert [f.name for f in tmp_path.iterdir()] == ["secret.key"]  # nothing else is in a file

    again, _ = make(tmp_path)
    assert again.workspace(user).gmail.connected


def test_finished_setup_is_remembered_for_any_browser(tmp_path):
    container, client = make(tmp_path)
    sign_in(container, client, "tl@example.com")
    assert client.put("/api/auth/setup", json={}).status_code == 204

    again, other = make(tmp_path)  # a restart, and another browser
    sign_in(again, other, "tl@example.com")
    assert other.get("/api/auth/me").json()["setup_done"] is True


def test_the_key_can_come_from_the_settings(tmp_path):
    key = Fernet.generate_key().decode()
    first, _ = make(tmp_path / "one", encryption_key=key)
    user = first.vault.join("tl@example.com")
    first.workspace(user).gmail._tokens.save("gmail", {"refresh_token": "r"})

    other, _ = make(tmp_path / "two", encryption_key=key)  # another computer
    assert other.workspace(other.vault.join("tl@example.com")).gmail.connected
    assert not (tmp_path / "one").exists() and not (tmp_path / "two").exists()

    wrong, _ = make(tmp_path / "three")
    with pytest.raises(DomainError, match="another key"):
        _ = wrong.workspace(wrong.vault.join("tl@example.com")).gmail.connected
    invalid, _ = make(tmp_path / "four", encryption_key="short")
    with pytest.raises(DomainError, match="ENCRYPTION_KEY"):
        invalid.sessions.create("tl@example.com")


@pytest.mark.parametrize(
    ("status", "reason", "said"),
    [
        (400, "Mail service not enabled", "no Gmail mailbox"),
        (403, "Gmail API has not been used in project 1 before or it is disabled.", "switched on"),
        (403, "Delegation denied", "403"),
    ],
)
def test_a_refusal_by_gmail_is_explained(tmp_path, monkeypatch, status, reason, said):
    container, _ = make(tmp_path)
    source = container.workspace(container.vault.join("tl@example.com")).gmail
    body = json.dumps({"error": {"code": status, "message": reason}}).encode()
    answer = httplib2.Response({"status": status, "content-type": "application/json"})
    http = HttpMockSequence([(answer, body)])
    real = gmail_module.build
    monkeypatch.setattr(
        gmail_module, "build", lambda *a, credentials, **k: real(*a, http=http, **k)
    )
    with pytest.raises(DomainError, match=said):
        source._address(None)
    assert not source.connected


def test_a_star_lets_everyone_edit_the_chart(tmp_path):
    for listed, may in (("*", True), ("boss@example.com", False)):
        container, client = make(tmp_path, admin_emails=listed)
        sign_in(container, client, "tl@example.com")
        assert client.get("/api/auth/me").json()["may_edit_chart"] is may
