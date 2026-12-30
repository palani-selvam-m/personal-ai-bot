"""Records what the app does, as traces made of nested steps.

`Tracer` begins a trace. Everything below it only says `with step(...)`, wherever it is: the trace
under way is known from the context, and without one nothing is recorded. Only names from the code
and kinds of errors are taken here, never a text somebody wrote.
"""

import asyncio
import logging
import re
import secrets
import time
from collections.abc import AsyncGenerator, Iterator
from contextlib import aclosing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal

from assistant.application.ports.traces import TraceSink
from assistant.domain.entities.trace import Step, Trace
from assistant.domain.policies.prices import cost

STOPPED = (asyncio.CancelledError, GeneratorExit, KeyboardInterrupt)
# A look at a running follow-up is only worth keeping if one of these happened, or it failed.
WORTH_KEEPING = {"ai", "message", "change", "colleague"}


@dataclass
class _Work:
    """A trace under way."""

    trace: Trace
    sink: TraceSink
    quiet: bool
    steps: list[Step] = field(default_factory=list)
    clocks: dict[str, float] = field(default_factory=dict)
    over: bool = False


@dataclass
class _Place:
    work: _Work
    step: Step | None  # None: directly below the trace


_here: ContextVar[_Place | None] = ContextVar("trace", default=None)
_works: dict[str, _Work] = {}  # step -> its trace, only while the step is under way


def current() -> str:
    """The number of the trace under way, or ""."""
    place = _here.get()
    return place.work.trace.id if place else ""


def conversation() -> str:
    """The ID of the chat that the question under way was asked in, or ""."""
    place = _here.get()
    return place.work.trace.conversation_id if place else ""


def origin() -> str:
    """The trace that work prepared now should point back to: the one it all began with."""
    place = _here.get()
    return (place.work.trace.cause or place.work.trace.id) if place else ""


def kind_of(error: BaseException) -> str:
    """Our own errors wrap the real one, whose kind says more."""
    return type(error.__cause__ or error).__name__


def start(kind: str, name: str, user_id: str = "") -> Step | None:
    """For what has no `with`. The step belongs to whatever is under way here."""
    place = _here.get()
    if place is None or place.work.over:
        return None
    above = place.step
    made = Step(
        id=secrets.token_hex(8),
        trace_id=place.work.trace.id,
        kind=kind,
        name=re.sub(r"[^\w .:-]", "", name)[:80],
        started_at=datetime.now(UTC),
        parent_id=above.id if above else "",
        user_id=user_id or (above.user_id if above else place.work.trace.user_id),
    )
    place.work.clocks[made.id] = time.perf_counter()
    place.work.steps.append(made)
    _works[made.id] = place.work
    return made


def finish(made: Step | None, error: BaseException | None = None, failed: str = "") -> None:
    """`failed`: the kind of a failure that was reported without an exception."""
    work = _works.pop(made.id, None) if made else None
    if work is None or work.over:
        return
    made.seconds = time.perf_counter() - work.clocks.pop(made.id)
    if made.status == "running":
        made.status, made.error = _outcome(error, failed)
    if made.kind == "ai":
        made.cost = cost(
            made.model, made.started_at, made.input_tokens, made.output_tokens, made.cached_tokens
        )


def _outcome(error: BaseException | None, failed: str = "") -> tuple[str, str]:
    if isinstance(error, STOPPED):
        return "stopped", ""
    if error or failed:
        return "failed", failed or kind_of(error)
    return "done", ""


@contextmanager
def step(kind: str, name: str, user_id: str = "") -> Iterator[Step]:
    """What happens inside belongs to this step. Without a trace, the step given is of no use."""
    made = start(kind, name, user_id)
    if made is None:
        yield Step("", "", kind, name, datetime.now(UTC))
        return
    token = _here.set(_Place(_works[made.id], made))
    try:
        yield made
    except BaseException as error:
        finish(made, error)
        raise
    else:
        finish(made)
    finally:
        _here.reset(token)


def fail(made: Step | Trace, error: BaseException | str) -> None:
    """For a failure that is dealt with, and so does not come out as an exception."""
    kind = error if isinstance(error, str) else kind_of(error)
    made.status, made.error = "failed", kind


def waited(seconds: float) -> None:
    """Time spent on our own request limit, for the AI call under way at this place."""
    place = _here.get()
    if place is None:
        return
    parent = place.step.id if place.step else ""
    for made in reversed(place.work.steps):
        if made.kind == "ai" and made.parent_id == parent and made.status == "running":
            made.waited += seconds
            return


class Running:
    """A trace, or a step in the one that was already under way."""

    def __init__(self, work: _Work | None, made: Step | None = None) -> None:
        self._work = work
        self._step = made
        self._clock = time.perf_counter()

    @property
    def id(self) -> str:
        return self._work.trace.id if self._work else ""

    @contextmanager
    def active(self) -> Iterator[None]:
        """What happens inside belongs to it."""
        token = _here.set(_Place(self._work, self._step) if self._work else None)
        try:
            yield
        finally:
            _here.reset(token)

    def keep(self) -> None:
        """It was no quiet look: something came of it."""
        if self._work:
            self._work.quiet = False

    def fail(self, error: BaseException | str) -> None:
        if self._work:
            fail(self._step or self._work.trace, error)

    def close(self, error: BaseException | None = None) -> None:
        if self._work is None or self._work.over:
            return
        if self._step:
            finish(self._step, error)
            return
        work, trace = self._work, self._work.trace
        for made in work.steps:
            if made.status == "running" and made.id in _works:
                finish(made, asyncio.CancelledError())
        work.over = True
        trace.seconds = time.perf_counter() - self._clock
        if trace.status == "running":
            trace.status, trace.error = _outcome(error)
        calls = [s for s in work.steps if s.kind == "ai"]
        trace.ai_calls = len(calls)
        trace.input_tokens = sum(s.input_tokens or 0 for s in calls)
        trace.output_tokens = sum(s.output_tokens or 0 for s in calls)
        trace.cost = sum((s.cost for s in calls if s.cost is not None), Decimal(0))
        trace.unpriced = sum(s.cost is None for s in calls)
        eventful = trace.status != "done" or any(
            s.kind in WORTH_KEEPING or s.status == "failed" for s in work.steps
        )
        if eventful or not work.quiet:
            work.sink.ended(trace, work.steps)


class Tracer:
    """Begins traces for one person. Without a sink nothing is recorded."""

    def __init__(self, sink: TraceSink | None = None, user_id: str = "") -> None:
        self._sink = sink
        self._user_id = user_id

    def of(self, user_id: str) -> "Tracer":
        return Tracer(self._sink, user_id)

    def begin(
        self,
        kind: str,
        name: str,
        *,
        cause: str = "",
        conversation_id: str = "",
        apart: bool = False,
        quiet: bool = False,
    ) -> Running:
        """A new trace, or a step if one is under way and this is not `apart` from it.

        `quiet`: recorded only if something came of it.
        """
        if _here.get() and not apart:
            return Running(_here.get().work, start(kind, name, self._user_id))
        if self._sink is None:
            return Running(None)
        trace = Trace(
            id=secrets.token_hex(16),
            kind=kind,
            name=name,
            started_at=datetime.now(UTC),
            user_id=self._user_id,
            cause=cause,
            conversation_id=conversation_id,
        )
        if not quiet:
            # A copy: this one goes on changing. After a crash the beginning is what is left.
            self._sink.begun(replace(trace))
        return Running(_Work(trace, self._sink, quiet))

    @contextmanager
    def trace(self, kind: str, name: str, **values) -> Iterator[Running]:
        running = self.begin(kind, name, **values)
        try:
            with running.active():
                yield running
        except BaseException as error:
            running.close(error)
            raise
        else:
            running.close()

    def event(
        self, kind: str, name: str, error: BaseException | None = None, cause: str = ""
    ) -> None:
        """Something that happened at one moment, such as a sign-in."""
        if self._sink:
            trace = Trace(
                secrets.token_hex(16), kind, name, datetime.now(UTC), self._user_id, cause
            )
            trace.status, trace.error = _outcome(error)
            self._sink.ended(trace, [])


async def following[T](
    running: Running, events: AsyncGenerator[T, None]
) -> AsyncGenerator[T, None]:
    """The same events, made as part of `running`, which ends with them.

    The web server asks for each event from a task of its own, so the place is set anew each time.
    """
    try:
        async with aclosing(events):
            while True:
                with running.active():
                    try:
                        event = await anext(events)
                    except StopAsyncIteration:
                        break
                yield event
    except BaseException as error:
        running.close(error)
        raise
    running.close()


class TraceNumber(logging.Filter):
    """Adds the trace to a log line, so that it can be found on the Monitoring & Metrics page."""

    def filter(self, record: logging.LogRecord) -> bool:
        if number := current():
            record.msg = f"{record.msg} (trace {number})"
        return True
