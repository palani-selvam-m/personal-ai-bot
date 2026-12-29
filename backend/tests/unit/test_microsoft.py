import asyncio
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.entities.identity import Employee, Login
from assistant.domain.errors import DomainError
from assistant.infrastructure.agent.nodes import specialist, supervise
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.microsoft import MicrosoftClient, MicrosoftLogin, Outlook
from assistant.interfaces.http.app import create_app

MS = {"ms_tenant_id": "tenant-1", "ms_client_id": "id", "ms_client_secret": "secret"}
ACCOUNT = Login("microsoft", "m-1", "tl@company.com")
MAIL = {
    "conversationId": "c'1",
    "subject": "Invoice",
    "receivedDateTime": "2026-01-02T00:00:00Z",
    "bodyPreview": "Please",
    "body": {"content": "Please pay"},
    "from": {"emailAddress": {"name": "A", "address": "a@client.com"}},
}


def fake_microsoft(seen):
    def handler(request):
        seen.append(request)
        if request.url.path.endswith("/token"):
            return httpx.Response(
                200,
                json={"access_token": "at", "refresh_token": "rt", "scope": "Mail.Read User.Read"},
            )
        if request.url.path.endswith("/me"):
            return httpx.Response(200, json={"id": "m-1", "userPrincipalName": "TL@Company.com"})
        return httpx.Response(200, json={"value": [MAIL]})

    client = MicrosoftClient(Settings(_env_file=None, **MS), httpx.MockTransport(handler))
    return client


def state_of(url):
    return parse_qs(urlsplit(url).query)["state"][0]


def test_sign_in_returns_the_company_address(tmp_path):
    seen = []
    login = MicrosoftLogin(fake_microsoft(seen))
    url, state = login.start("tl@company.com")
    assert urlsplit(url).path == "/tenant-1/oauth2/v2.0/authorize"
    assert "Mail.Read" not in parse_qs(urlsplit(url).query)["scope"][0]
    assert login.finish(state, "code") == ACCOUNT


@pytest.mark.parametrize("tenant", ["", "common", "Organizations"])
def test_a_shared_tenant_is_refused(tenant):
    values = {**MS, "ms_tenant_id": tenant}
    with pytest.raises(DomainError):
        MicrosoftLogin(MicrosoftClient(Settings(_env_file=None, **values))).start()


def test_outlook_connects_searches_and_reads(tmp_path):
    seen = []
    outlook = Outlook(fake_microsoft(seen), TokenStore(tmp_path))
    outlook.finish(state_of(outlook.authorization_url()), "code")
    assert (outlook.connected, outlook.account) == (True, "tl@company.com")

    search, read = outlook.tools()
    found = asyncio.run(search.ainvoke({"query": "subject:invoice"}))
    assert found[0]["subject"] == "Invoice"
    assert "Please pay" in asyncio.run(read.ainvoke({"thread_id": "c'1"}))
    assert seen[-1].url.params["$filter"] == "conversationId eq 'c''1'"
    assert all(r.method == "GET" for r in seen if r.url.host == "graph.microsoft.com")


def test_microsoft_sign_in_route_creates_a_session(tmp_path, monkeypatch, vault):
    vault.signed_in(vault.join("tl@company.com"), ACCOUNT)
    settings = Settings(_env_file=None, data_dir=tmp_path, onboarding_enabled=True, **MS)
    container = build_container(settings)
    client = TestClient(create_app(container), base_url="http://localhost", client=("127.0.0.1", 1))

    async def read(mcp):
        return Employee("E-tl@company.com", "tl@company.com", "TL", True)

    container.still_employed._read = read
    start = client.get("/api/auth/microsoft/start", follow_redirects=False)
    monkeypatch.setattr(container.microsoft_login, "finish", lambda *_: ACCOUNT)

    client.get(
        "/api/connections/outlook/callback",
        params={"state": state_of(start.headers["location"]), "code": "c"},
        follow_redirects=False,
    )

    assert client.get("/api/auth/me").json()["email"] == "tl@company.com"
    names = [item["name"] for item in client.get("/api/connections").json()["items"]]
    assert names == ["gmail", "outlook", "erp", "teams"]


def test_the_agent_gets_the_outlook_tools(tmp_path, monkeypatch, vault):
    bound = []

    class FakeModel(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            bound.extend(tool.name for tool in tools)
            return self

    class FakeSupervisor:
        def with_structured_output(self, schema):
            return self

        async def ainvoke(self, messages):
            task = {"specialist": "communication", "task": "new mail"}
            return supervise.Plan(assignments=[task], needs_followup=False)

    reply = iter([AIMessage(content="done")])
    monkeypatch.setattr(supervise, "chat_model", lambda _: FakeSupervisor())
    monkeypatch.setattr(specialist, "chat_model", lambda _: FakeModel(messages=reply))
    settings = Settings(_env_file=None, data_dir=tmp_path, openai_api_key="test", **MS)
    user = build_container(settings).workspace(vault.join("tl@company.com"))
    user.outlook._tokens.save("outlook", {"email": "tl@company.com"})

    answer = asyncio.run(user.ask_agent("Any new mail?", []))

    assert bound == ["outlook_search", "outlook_read_thread"]
    assert answer.warnings == []
