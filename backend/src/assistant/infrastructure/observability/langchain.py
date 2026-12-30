"""Records AI calls and tool calls made through LangChain.

It takes names, token counts and times, and nothing else: what is passed to it also holds every
prompt, answer and record.
"""

import time
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.outputs import LLMResult

from assistant.application import tracing
from assistant.domain.entities.trace import Step


class Calls(BaseCallbackHandler):
    run_inline = True  # in the caller's context, which says what the call belongs to

    def __init__(self) -> None:
        self._steps: dict[UUID, tuple[Step, float]] = {}

    def on_chat_model_start(
        self, serialized: Any, messages: Any, *, run_id: UUID, metadata: Any = None, **_: Any
    ) -> None:
        about = metadata or {}
        if made := self._begin(run_id, "ai", "chat"):
            made.provider = str(about.get("ls_provider") or "")
            made.model = str(about.get("ls_model_name") or "").removeprefix("models/")

    def on_llm_new_token(self, token: Any, *, run_id: UUID, **_: Any) -> None:
        if found := self._steps.get(run_id):
            made, began = found
            if made.first_words is None:
                made.first_words = time.perf_counter() - began

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **_: Any) -> None:
        made = self._end(run_id)
        if made is None:
            return
        try:
            usage = response.generations[0][0].message.usage_metadata
        except (AttributeError, IndexError):
            usage = None
        if usage:
            made.input_tokens = usage.get("input_tokens")
            made.output_tokens = usage.get("output_tokens")
            made.cached_tokens = (usage.get("input_token_details") or {}).get("cache_read")
            made.thinking_tokens = (usage.get("output_token_details") or {}).get("reasoning")
        tracing.finish(made)

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **_: Any) -> None:
        tracing.finish(self._end(run_id), error)

    def on_tool_start(
        self,
        serialized: dict[str, Any] | None,
        input_str: str,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **about: Any,
    ) -> None:
        if parent_run_id in self._steps:
            return  # a tool that only guards another one
        name = (serialized or {}).get("name") or about.get("name") or "tool"
        self._begin(run_id, "tool", name)

    def on_tool_end(self, output: Any, *, run_id: UUID, **_: Any) -> None:
        refused = getattr(output, "status", "") == "error"
        tracing.finish(self._end(run_id), failed="ToolError" if refused else "")

    def on_tool_error(self, error: BaseException, *, run_id: UUID, **_: Any) -> None:
        tracing.finish(self._end(run_id), error)

    def _begin(self, run_id: UUID, kind: str, name: str) -> Step | None:
        if run_id in self._steps:  # attached twice: to the tool, and to the run it is part of
            return None
        made = tracing.start(kind, name)
        if made:
            self._steps[run_id] = made, time.perf_counter()
        return made

    def _end(self, run_id: UUID) -> Step | None:
        found = self._steps.pop(run_id, None)
        return found and found[0]


CALLS = Calls()  # one for everything: what a call belongs to comes from the context
