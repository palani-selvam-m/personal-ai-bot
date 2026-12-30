import asyncio
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.errors import DomainError
from assistant.infrastructure.agent.nodes import specialist, supervise
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.microsoft import MicrosoftClient, Outlook
from assistant.interfaces.http.app import create_app

MS = {"ms_tenant_id": "tenant-1", "ms_client_id": "id", "ms_client_secret": "secret"}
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


@pytest.mark.parametrize("tenant", ["", "common", "Organizations"])
def test_a_shared_tenant_is_refused(tmp_path, tenant):
    values = {**MS, "ms_tenant_id": tenant}
    with pytest.raises(DomainError):
        client = MicrosoftClient(Settings(_env_file=None, **values))
        Outlook(client, TokenStore(tmp_path)).authorization_url()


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


def test_outlook_is_one_of_the_connections(tmp_path, vault):
    settings = Settings(_env_file=None, data_dir=tmp_path, onboarding_enabled=True, **MS)
    container = build_container(settings)
    client = TestClient(create_app(container), base_url="http://localhost", client=("127.0.0.1", 1))
    client.cookies.set("tl_session", container.sessions.create(vault.join("tl@company.com")))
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
