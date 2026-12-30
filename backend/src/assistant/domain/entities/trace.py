"""What ran, for how long and at what cost. Never what was asked, found or answered."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal

Status = Literal["running", "done", "failed", "stopped", "interrupted"]


@dataclass
class Step:
    """One thing done for a trace. Those with `kind` "ai" also have a model and tokens."""

    id: str  # 16 hex digits, as OpenTelemetry has them
    trace_id: str
    kind: str
    name: str
    started_at: datetime
    parent_id: str = ""  # "" is the trace itself
    user_id: str = ""  # whose assistant did it, which can be a colleague's
    seconds: float = 0
    status: Status = "running"
    error: str = ""  # its kind, never its text
    provider: str = ""
    model: str = ""
    input_tokens: int | None = None  # with the cached ones
    output_tokens: int | None = None  # with the thinking ones
    cached_tokens: int | None = None
    thinking_tokens: int | None = None
    first_words: float | None = None  # seconds until the model began to reply
    waited: float = 0  # seconds spent on our own request limit, part of `seconds`
    cost: Decimal | None = None  # US dollars at list price; None if the price is not known


@dataclass
class Trace:
    """One request from beginning to end: a question, a weekly run, a click, a sign-in."""

    id: str  # 32 hex digits
    kind: str
    name: str
    started_at: datetime
    user_id: str = ""  # "" for a sign-in by someone unknown
    cause: str = ""  # the trace that led to this one, for work that began later
    conversation_id: str = ""
    seconds: float = 0
    status: Status = "running"
    error: str = ""
    ai_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost: Decimal = Decimal(0)
    unpriced: int = 0  # AI calls that are missing from `cost`
