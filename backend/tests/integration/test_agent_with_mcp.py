import asyncio
import sys
from pathlib import Path

import anyio
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from mcp.client import stdio

from assistant.config import Settings
from assistant.container import build_container
from assistant.infrastructure.agent.nodes import specialist, supervise
from assistant.infrastructure.agent.nodes.supervise import Plan

SERVER = str(Path(__file__).with_name("fake_mcp_server.py"))


class FakeModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        # delete_task is on the allow-list too, but it changes data
        assert [t.name for t in tools] == ["get_tasks"]
        return self


class FakeSupervisor:
    def with_structured_output(self, schema):
        return self

    async def ainvoke(self, messages):
        task = {"specialist": "task", "task": "Find pending tasks"}
        return Plan(assignments=[task], needs_followup=False)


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
    monkeypatch.setattr(supervise, "chat_model", lambda _: FakeSupervisor())
    # This fake cannot stream a tool call.
    model = FakeModel(messages=replies, disable_streaming=True)
    monkeypatch.setattr(specialist, "chat_model", lambda _: model)
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        openai_api_key="test",
        erp_mcp_command=sys.executable,
        erp_mcp_args=[SERVER],
        erp_mcp_allowed_tools="get_tasks,delete_task",
    )

    answer = asyncio.run(build_container(settings).ask_agent("Pending tasks?", []))

    assert answer.text == "T-2 is pending."
    assert answer.tools_used == ["get_tasks"]
    assert answer.warnings == []


def test_stopping_still_closes_the_mcp_process(tmp_path, monkeypatch):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        erp_mcp_command=sys.executable,
        erp_mcp_args=[SERVER],
        erp_mcp_allowed_tools="get_tasks,delete_task",
    )
    started = []
    create = stdio._create_platform_compatible_process

    async def recording(*args, **kwargs):
        started.append(await create(*args, **kwargs))
        return started[-1]

    monkeypatch.setattr(stdio, "_create_platform_compatible_process", recording)
    mcp = build_container(settings).mcp

    async def stop_while_open():
        # The web server stops a request with a cancel scope, which cancels every await in it.
        with anyio.move_on_after(30) as scope:
            async with mcp.tools("erp") as tools:
                assert [t.name for t in tools] == ["get_tasks"]
                scope.cancel()
                await anyio.sleep(10)
        assert await asyncio.wait_for(started[0].wait(), 10) is not None

    asyncio.run(stop_while_open())
