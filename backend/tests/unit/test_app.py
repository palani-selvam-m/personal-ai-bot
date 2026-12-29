import json
from dataclasses import replace

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from assistant.application.use_cases.ask_agent import AskAgent
from assistant.application.use_cases.decide_actions import DecideActions
from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.entities.answer import Answer, Progress, TextDelta
from assistant.domain.errors import DomainError
from assistant.infrastructure.models.jev import JevRouter
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.erp_actions import ErpActionRunner
from assistant.interfaces.http.app import create_app
from evals.sources import FakeMemory


def empty_settings(tmp_path, **values):
    return Settings(_env_file=None, data_dir=tmp_path, **values)


class FakeAgent:
    def __init__(self, *actions):
        self.actions = list(actions)

    async def ask(self, question, history, can_teach, can_act, can_follow_up=False, others=False):
        self.can_act = can_act
        return Answer(text=f"echo: {question}", tools_used=["gmail_search"], actions=self.actions)

    async def stream(
        self, question, history, can_teach, can_act, can_follow_up=False, others=False
    ):
        yield Progress("Checking Gmail")
        yield TextDelta("echo")
        if question == "break":
            raise RuntimeError("boom")
        yield await self.ask(question, history, can_teach, can_act)


def client(tmp_path, agent=None, memories=None, conversations=None, actions=None, erp=None):
    container = build_container(empty_settings(tmp_path))
    if agent:
        container = replace(container, ask_agent=AskAgent(agent, conversations, actions))
    if actions:
        decide = DecideActions(actions, ErpActionRunner(erp))
        container = replace(container, actions=actions, decide_actions=decide)
    if memories:
        container = replace(container, memories=memories)
    app = create_app(container)
    api = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5000))
    api.agent = agent
    return api


class FakeConversations:
    configured = True

    def __init__(self, fails=False):
        self.saved = []
        self._fails = fails

    async def append(self, conversation_id, messages):
        if self._fails:
            raise DomainError("No connection.")
        self.saved.append((conversation_id, [m.content for m in messages]))


CHAT = "6f1c2f9e-3f1b-4c55-9c57-0d6a7f0a1b2c"
TUNNEL = {"x-forwarded-for": "203.0.113.5"}


@pytest.mark.parametrize("path", ["/api/ask", "/api/ask/stream"])
def test_finished_answers_are_saved_for_the_local_user_only(tmp_path, path):
    chats = FakeConversations()
    api = client(tmp_path, FakeAgent(), conversations=chats)
    body = {"question": "status?", "conversation_id": CHAT}
    assert "echo: status?" in api.post(path, json=body, headers=TUNNEL).text
    api.post(path, json={"question": "status?"})
    assert chats.saved == []
    api.post(path, json=body)
    assert chats.saved == [(CHAT, ["status?", "echo: status?"])]


def test_an_answer_that_cannot_be_saved_is_still_given(tmp_path):
    api = client(tmp_path, FakeAgent(), conversations=FakeConversations(fails=True))
    answer = api.post("/api/ask", json={"question": "status?", "conversation_id": CHAT}).json()
    assert answer["text"] == "echo: status?"
    assert answer["warnings"] == ["This chat was not saved. No connection."]


def test_memories_can_be_managed_on_this_computer_only(tmp_path):
    api = client(tmp_path, memories=FakeMemory())
    fact = {"kind": "fact", "text": "Ravi leads testing."}
    saved = api.post("/api/memories", json=fact).json()
    changed = api.put(f"/api/memories/{saved['id']}", json={**fact, "text": "John does."}).json()
    assert api.get("/api/memories").json() == {"configured": True, "items": [changed]}
    assert api.post("/api/memories", json={"kind": "playbook", "text": "1."}).status_code == 400
    assert (changed["active"], changed["origin"]) == (True, "page")
    switch = f"/api/memories/{saved['id']}/active"
    assert api.put(switch, json={"active": False}).status_code == 204
    assert api.get("/api/memories").json()["items"] == [{**changed, "active": False}]
    unknown = "/api/memories/00000000-0000-0000-0000-000000000009/active"
    assert api.put(unknown, json={"active": False}).status_code == 400
    for method, path in (
        ("GET", "/api/memories"),
        ("PUT", switch),
        ("DELETE", f"/api/memories/{saved['id']}"),
        ("GET", "/api/conversations"),
        ("GET", f"/api/conversations/{CHAT}"),
        ("DELETE", f"/api/conversations/{CHAT}"),
    ):
        assert api.request(method, path, headers=TUNNEL).status_code == 403
    assert api.delete(f"/api/memories/{saved['id']}").status_code == 204
    assert api.get("/api/memories").json()["items"] == []


def test_without_a_database_memory_is_simply_off(tmp_path):
    api = client(tmp_path)
    for path in ("/api/memories", "/api/conversations", "/api/actions"):
        assert api.get(path).json() == {"configured": False, "items": []}
    response = api.post("/api/memories", json={"kind": "fact", "text": "x"})
    assert (response.status_code, "DATABASE_URL" in response.json()["detail"]) == (400, True)


def test_ask_returns_the_answer(tmp_path):
    response = client(tmp_path, FakeAgent()).post("/api/ask", json={"question": " status? "})
    assert response.json()["text"] == "echo: status?"
    assert response.json()["tools_used"] == ["gmail_search"]


def stream_lines(client, question):
    response = client.post("/api/ask/stream", json={"question": question})
    assert response.status_code == 200
    return [json.loads(line) for line in response.text.splitlines()]


def test_ask_stream_ends_with_the_answer(tmp_path):
    assert stream_lines(client(tmp_path, FakeAgent()), " status? ") == [
        {"type": "progress", "text": "Checking Gmail"},
        {"type": "delta", "text": "echo"},
        {
            "type": "done",
            "text": "echo: status?",
            "tools_used": ["gmail_search"],
            "warnings": [],
            "learned": [],
            "playbook": "",
            "actions": [],
            "jobs": [],
        },
    ]


def test_ask_stream_reports_errors_as_a_line(tmp_path):
    (missing_key,) = stream_lines(client(tmp_path), "status?")
    assert missing_key["type"] == "error"
    assert "OPENAI_API_KEY" in missing_key["detail"]
    (empty,) = stream_lines(client(tmp_path, FakeAgent()), "  ")
    assert empty == {"type": "error", "detail": "The question is empty."}
    broken = stream_lines(client(tmp_path, FakeAgent()), "break")
    assert broken[-1] == {"type": "error", "detail": "RuntimeError: boom"}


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
