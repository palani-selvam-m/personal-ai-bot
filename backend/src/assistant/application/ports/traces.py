from typing import Protocol

from assistant.domain.entities.trace import Step, Trace


class TraceSink(Protocol):
    """Where traces go. It must return at once and never raise: it is called while working."""

    def begun(self, trace: Trace) -> None: ...

    def ended(self, trace: Trace, steps: list[Step]) -> None: ...
