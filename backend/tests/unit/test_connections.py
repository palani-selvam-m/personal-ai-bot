import pytest
from fastapi.testclient import TestClient

from assistant.config import Settings
from assistant.container import build_container
from assistant.interfaces.http.app import create_app

ERP = {"url": "https://erp.example/mcp", "token": "secret-token"}


def make(tmp_path, **values):
    container = build_container(Settings(_env_file=None, data_dir=tmp_path, **values))
    app = create_app(container)
    return container, TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5000))


def test_google_client_entered_in_the_ui_is_stored_encrypted(tmp_path):
    container, client = make(tmp_path)
    body = {"client_id": "my-id", "client_secret": "my-secret"}
    assert client.put("/api/connections/gmail/config", json=body).status_code == 204
    assert container.config.google() == ("my-id", "my-secret")
    assert b"my-secret" not in (tmp_path / "google.token").read_bytes()


def test_changing_the_erp_url_drops_the_old_token_and_tools(tmp_path):
    container, client = make(tmp_path)
    client.put("/api/connections/erp", json=ERP)
    client.put("/api/connections/erp/tools", json={"allowed": ["get_tasks"]})
    client.put("/api/connections/erp", json={"url": ERP["url"]})
    assert container.config.erp() == {**ERP, "allowed": ["get_tasks"]}
    client.put("/api/connections/erp", json={"url": "https://other.example/mcp"})
    assert container.config.erp()["token"] == ""
    assert container.config.erp()["allowed"] == []


def test_env_token_is_not_sent_to_a_url_from_the_ui(tmp_path):
    container, client = make(tmp_path, erp_mcp_token="env-token")
    client.put("/api/connections/erp", json={"url": "https://other.example/mcp"})
    assert container.config.erp()["token"] == ""


@pytest.mark.parametrize(
    "headers",
    [
        {"x-forwarded-for": "203.0.113.5"},
        {"host": "demo.ngrok-free.app"},
        {"origin": "https://evil.example"},
    ],
)
def test_settings_cannot_be_changed_from_outside(tmp_path, headers):
    container, client = make(tmp_path)
    assert client.put("/api/connections/erp", json=ERP, headers=headers).status_code == 403
    assert client.get("/api/connections", headers=headers).json()["editable"] is False
    assert container.config.erp()["url"] == ""


def test_status_lists_gmail_tools(tmp_path):
    _, client = make(tmp_path)
    gmail = client.get("/api/connections").json()["items"][0]
    assert [t["name"] for t in gmail["tools"]] == ["gmail_read_thread", "gmail_search"]
    assert all(t["allowed"] for t in gmail["tools"])
