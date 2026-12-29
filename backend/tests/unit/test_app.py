from dataclasses import replace

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from assistant.application.use_cases.ask_agent import AskAgent
from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.entities.answer import Answer
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.security.token_store import TokenStore
from assistant.interfaces.http.app import create_app


def empty_settings(tmp_path, **values):
    return Settings(_env_file=None, data_dir=tmp_path, **values)


class FakeAgent:
    async def ask(self, question, history):
        return Answer(text=f"echo: {question}", tools_used=["gmail_search"])


def client(tmp_path, agent=None):
    container = build_container(empty_settings(tmp_path))
    if agent:
        container = replace(container, ask_agent=AskAgent(agent))
    app = create_app(container)
    return TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5000))


def test_ask_returns_the_answer(tmp_path):
    response = client(tmp_path, FakeAgent()).post("/api/ask", json={"question": " status? "})
    assert response.json()["text"] == "echo: status?"
    assert response.json()["tools_used"] == ["gmail_search"]


def test_ask_without_openai_key_explains(tmp_path):
    response = client(tmp_path).post("/api/ask", json={"question": "status?"})
    assert response.status_code == 400
    assert "OPENAI_API_KEY" in response.json()["detail"]


def test_connections_when_nothing_is_configured(tmp_path):
    response = client(tmp_path).get("/api/connections")
    assert [item["status"] for item in response.json()["items"]] == ["not_configured"] * 3


def test_tokens_are_encrypted_on_disk(tmp_path):
    store = TokenStore(tmp_path)
    store.save("gmail", {"refresh_token": "very-secret"})
    assert b"very-secret" not in (tmp_path / "gmail.token").read_bytes()
    assert store.load("gmail") == {"refresh_token": "very-secret"}
    Fernet((tmp_path / "secret.key").read_bytes())
    store.delete("gmail")
    assert store.load("gmail") is None


def test_teams_write_tools_are_not_allowed(tmp_path):
    allowed = build_container(empty_settings(tmp_path)).mcp.allowed_names("teams")
    assert "teams_get_messages" in allowed
    assert not allowed & {"teams_send_message", "teams_delete_message", "teams_do"}


@pytest.mark.parametrize(
    ("scores", "expected"),
    [({"gmail": 0.9, "erp": 0.1}, ["gmail"]), ({"gmail": 0.0, "erp": 0.0}, ["gmail", "erp"])],
)
def test_jev_chooses_sources(scores, expected):
    def handler(request):
        answers = {name: {"type": "noul", "noul": value} for name, value in scores.items()}
        return httpx.Response(200, json={"answers": answers})

    router = JevRouter("key", "jev-latest", httpx.MockTransport(handler))
    import asyncio

    assert asyncio.run(router.choose("q", ["gmail", "erp"])) == expected
