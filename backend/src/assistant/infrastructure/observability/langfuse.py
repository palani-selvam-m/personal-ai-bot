"""Passes finished traces on to Langfuse, through its OpenTelemetry entrance.

Not with Langfuse's own library: that one records every text by itself, and cannot say when
something in the past began. Here `_attributes` is all that ever leaves. No text, name or
address is among it; people are a code that only this app can make, and chats their number.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import httpx
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.trace import SpanContext, SpanKind, Status, StatusCode, TraceFlags

from assistant.config import Settings
from assistant.domain.entities.trace import Step, Trace

TIMEOUT = 5  # seconds
# How Langfuse names what we call a step. Anything else is a plain "span".
TYPES = {"ai": "generation", "tool": "tool", "agent": "agent"}
# The names of the OpenTelemetry rules for AI, which are still marked "in development".
OPERATIONS = {"ai": "chat", "tool": "execute_tool", "agent": "invoke_agent"}


class Langfuse:
    def __init__(
        self,
        settings: Settings,
        key: Callable[[], bytes],
        exporter: SpanExporter | None = None,
    ) -> None:
        self._public = settings.langfuse_public_key.strip()
        self._secret = settings.langfuse_secret_key.strip()
        self._url = settings.langfuse_base_url.strip().rstrip("/")
        self._key = key
        self._exporter = exporter
        self._project = ""
        self._asked = False

    @property
    def configured(self) -> bool:
        return bool(self._exporter or (self._public and self._secret and self._url))

    def person(self, user_id: str) -> str:
        """The same person always has the same code, and nobody can work back from it."""
        if not user_id:
            return ""
        name = f"langfuse:{user_id}".encode()
        return hmac.new(self._key(), name, hashlib.sha256).hexdigest()[:12]

    async def send(self, trace: Trace, steps: list[Step]) -> bool:
        try:
            result = await asyncio.to_thread(self._open().export, self._spans(trace, steps))
        except Exception as error:
            logging.getLogger("assistant").warning("Langfuse: %s", type(error).__name__)
            return False
        return result is SpanExportResult.SUCCESS

    async def link(self, trace_id: str) -> str:
        """Its page in Langfuse, or ""."""
        if not (self._public and self._secret):
            return ""
        if not self._asked:
            self._asked = True
            try:
                async with httpx.AsyncClient(timeout=TIMEOUT) as http:
                    reply = await http.get(
                        f"{self._url}/api/public/projects", auth=(self._public, self._secret)
                    )
                self._project = reply.raise_for_status().json()["data"][0]["id"]
            except Exception as error:
                self._asked = False
                logging.getLogger("assistant").warning("Langfuse: %s", type(error).__name__)
        return f"{self._url}/project/{self._project}/traces/{trace_id}" if self._project else ""

    def _open(self) -> SpanExporter:
        if self._exporter is None:
            login = base64.b64encode(f"{self._public}:{self._secret}".encode()).decode()
            self._exporter = OTLPSpanExporter(
                endpoint=f"{self._url}/api/public/otel/v1/traces",
                headers={
                    "Authorization": f"Basic {login}",
                    "x-langfuse-ingestion-version": "4",
                },
                timeout=TIMEOUT,
            )
        return self._exporter

    def _spans(self, trace: Trace, steps: list[Step]) -> list[ReadableSpan]:
        root = trace.id[16:]
        everywhere = {"langfuse.trace.name": f"{trace.kind}: {trace.name}"}
        if person := self.person(trace.user_id):
            everywhere["user.id"] = person
        if trace.conversation_id:
            everywhere["session.id"] = trace.conversation_id
        spans = [_span(trace, trace.id, root, "", everywhere)]
        for step in steps:
            about = {**everywhere, **self._attributes(step)}
            spans.append(_span(step, trace.id, step.id, step.parent_id or root, about))
        return spans

    def _attributes(self, step: Step) -> dict[str, Any]:
        about: dict[str, Any] = {
            "langfuse.observation.type": TYPES.get(step.kind, "span"),
            "langfuse.observation.metadata.assistant_of": self.person(step.user_id),
        }
        if operation := OPERATIONS.get(step.kind):
            about["gen_ai.operation.name"] = operation
        if step.kind != "ai":
            return about
        about |= {
            "gen_ai.provider.name": step.provider,
            "gen_ai.request.model": step.model,
            "langfuse.observation.model.name": step.model,
            "langfuse.observation.metadata.waited_seconds": round(step.waited, 3),
        }
        if step.input_tokens is not None and step.output_tokens is not None:
            cached, thinking = step.cached_tokens or 0, step.thinking_tokens or 0
            # Langfuse adds these up, so what is part of another number is taken out of it.
            about["langfuse.observation.usage_details"] = json.dumps(
                {
                    "input": step.input_tokens - cached,
                    "input_cached_tokens": cached,
                    "output": step.output_tokens - thinking,
                    "output_reasoning_tokens": thinking,
                    "total": step.input_tokens + step.output_tokens,
                }
            )
        if step.cost is not None:
            about["langfuse.observation.cost_details"] = json.dumps({"total": float(step.cost)})
        if step.first_words is not None:
            began = step.started_at + timedelta(seconds=step.first_words)
            about["langfuse.observation.completion_start_time"] = json.dumps(began.isoformat())
        return about


def _span(
    what: Trace | Step, trace_id: str, span_id: str, parent_id: str, about: dict[str, Any]
) -> ReadableSpan:
    def place(number: str) -> SpanContext:
        flags = TraceFlags(TraceFlags.SAMPLED)
        return SpanContext(int(trace_id, 16), int(number, 16), False, flags)

    began = int(what.started_at.timestamp() * 1e9)
    bad = what.status in ("failed", "stopped", "interrupted")
    if bad:
        about = {
            **about,
            "langfuse.observation.level": "ERROR" if what.status == "failed" else "WARNING",
            "langfuse.observation.status_message": what.error or what.status,
            "error.type": what.error or what.status,
        }
    return ReadableSpan(
        name=what.name,
        context=place(span_id),
        parent=place(parent_id) if parent_id else None,
        resource=Resource({"service.name": "assistant"}),
        attributes=about,
        kind=SpanKind.INTERNAL,
        status=Status(StatusCode.ERROR if what.status == "failed" else StatusCode.UNSET),
        start_time=began,
        end_time=began + int(what.seconds * 1e9),
    )
