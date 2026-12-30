import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, ToolMessage

from assistant.config import Settings
from assistant.container import build_container
from assistant.infrastructure.agent.sources import collect
from assistant.infrastructure.sources.gmail import header_lines
from assistant.infrastructure.sources.mcp import McpSources, photo_address
from assistant.interfaces.http.app import create_app

SERVER = str(Path(__file__).parents[1] / "integration" / "fake_mcp_server.py")


def test_sources_come_from_tool_results():
    calls = [
        {"name": "get_doc", "args": {"doctype": "Sales Order", "name": "SO 1"}, "id": "a"},
        {"name": "gmail_search", "args": {"query": "x"}, "id": "b"},
    ]
    mail = {"title": "Invoice", "detail": "a@x.com", "url": "https://mail.google.com/x"}
    messages = [
        AIMessage(content="See https://made-up.example", tool_calls=calls),
        ToolMessage(content="{}", tool_call_id="a"),
        ToolMessage(content="[]", tool_call_id="b", artifact=[mail]),
    ]

    found = collect(messages, "https://erp.example/api/mcp")

    assert [(s.kind, s.title, s.url) for s in found] == [
        ("erp", "SO 1", "https://erp.example/app/sales-order/SO%201"),
        ("gmail", "Invoice", "https://mail.google.com/x"),
    ]


def test_gmail_tool_keeps_link_data_out_of_what_the_model_reads(tmp_path, monkeypatch):
    gmail = build_container(Settings(_env_file=None, data_dir=tmp_path)).gmail
    mail = {"thread_id": "1", "subject": "Hi", "from": "a@x.com"}
    monkeypatch.setattr(gmail, "_search", lambda *_: [mail])
    search = gmail.tools()[0]
    call = {"name": search.name, "args": {"query": "x"}, "id": "1", "type": "tool_call"}

    message = asyncio.run(search.ainvoke(call))

    assert message.artifact == [
        {"title": "Hi", "detail": "a@x.com", "url": "https://mail.google.com/mail/#all/1"}
    ]
    assert "thread_id" in message.content and "mail.google.com" not in message.content


def test_a_read_thread_is_listed_by_its_newest_message():
    text = "From: a\nDate: 1\nSubject: Old\nhi\n\n---\n\nFrom: b\nDate: 2\nSubject: New\nyo"
    assert header_lines(text) == {"from": "b", "date": "2", "subject": "New"}


@pytest.mark.parametrize(
    ("allowed", "name"), [("get_current_user", "Jane Doe"), ("get_tasks", "")]
)
def test_user_name_comes_from_the_erp_only_if_that_tool_is_allowed(tmp_path, allowed, name):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        erp_mcp_command=sys.executable,
        erp_mcp_args=[SERVER],
        erp_mcp_allowed_tools=allowed,
    )

    assert asyncio.run(build_container(settings).mcp.user_name()) == name


def test_feedback_keeps_no_text(tmp_path):
    container = build_container(Settings(_env_file=None, data_dir=tmp_path))
    api = TestClient(create_app(container), base_url="http://localhost")
    body = {"rating": "up", "tools_used": ["gmail_search"], "text": "private"}
    assert api.post("/api/feedback", json=body).status_code == 204
    saved = (tmp_path / "feedback.jsonl").read_text()
    assert "gmail_search" in saved and "private" not in saved


@pytest.mark.parametrize(
    ("path", "address"),
    [
        ("/files/me.jpg", "https://erp.example/files/me.jpg"),
        ("/private/files/me.jpg", "https://erp.example/private/files/me.jpg"),
        ("https://erp.example/files/me.jpg", "https://erp.example/files/me.jpg"),
        ("https://elsewhere.example/files/me.jpg", ""),
        ("//elsewhere.example/files/me.jpg", ""),
        ("http://erp.example/files/me.jpg", ""),
        ("/api/method/logout", ""),
        ("/files/../api/method/logout", ""),
        ("/files/%2e%2e/api/method/logout", ""),
    ],
)
def test_the_erp_token_only_goes_to_picture_files_on_the_erp(path, address):
    assert photo_address("https://erp.example/api/mcp", path) == address


def test_colleagues_pictures_are_read_once_and_only_from_the_erp(monkeypatch):
    reads, fetched = [], []

    class Sources(McpSources):
        erp_url = "https://erp.example.com/mcp"

        def client(self, server):
            return SimpleNamespace(connections="one")

        async def _read_pictures(self):
            reads.append(1)
            return {"E1": "/files/a.png", "E2": "https://elsewhere.example.com/files/b.png"}

        async def _download(self, erp_url, address):
            fetched.append(address)
            return b"picture", "image/png"

    async def look():
        sources = Sources(None, None, None)
        return await asyncio.gather(*[sources.team_photo(i) for i in ("E1", "E2", "E3")]), (
            await sources.team_photo("E1")
        )

    (first, outside, unknown), again = asyncio.run(look())

    assert first == again == (b"picture", "image/png")
    assert outside is None and unknown is None
    assert len(reads) == 1
    assert fetched == ["https://erp.example.com/files/a.png"]
