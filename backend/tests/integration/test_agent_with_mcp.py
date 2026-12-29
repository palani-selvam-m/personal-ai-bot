import asyncio
import sys
from pathlib import Path

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from assistant.config import Settings
from assistant.container import build_container
from assistant.infrastructure.agent import graph

SERVER = str(Path(__file__).with_name("fake_mcp_server.py"))


class FakeModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        assert [t.name for t in tools] == ["get_tasks"]  # delete_task is filtered out
        return self


def test_agent_calls_an_allowed_mcp_tool(tmp_path, monkeypatch):
    replies = iter(
        [
            AIMessage(
                content="",
                tool_calls=[{"name": "get_tasks", "args": {"project": "Demo"}, "id": "1"}],
            ),
            AIMessage(content="T-2 is pending."),
        ]
    )
    monkeypatch.setattr(graph, "ChatOpenAI", lambda **_: FakeModel(messages=replies))
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        openai_api_key="test",
        erp_mcp_command=sys.executable,
        erp_mcp_args=[SERVER],
        erp_mcp_allowed_tools="get_tasks",
    )

    answer = asyncio.run(build_container(settings).ask_agent("Pending tasks?", []))

    assert answer.text == "T-2 is pending."
    assert answer.tools_used == ["get_tasks"]
    assert answer.warnings == []
