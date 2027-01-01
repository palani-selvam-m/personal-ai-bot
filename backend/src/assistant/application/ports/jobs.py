from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from assistant.domain.entities.job import Details, Job, MessageState, Person, Watch
from assistant.domain.entities.timeline import Step
from assistant.domain.errors import DomainError


class Refused(DomainError):
    """The other side answered that it did not do it."""


@dataclass(frozen=True)
class ChatMessage:
    id: str
    mine: bool
    text: str
    at: datetime


@dataclass(frozen=True)
class RecordState:
    states: list[str]  # the record can have a status and a workflow state

    def __str__(self) -> str:
        return " / ".join(self.states) or "no state"


class JobStorePort(Protocol):
    """One user's jobs, with everything sent and received for them."""

    @property
    def configured(self) -> bool: ...

    async def add(self, jobs: list[Job], conversation_id: str | None) -> list[Job]: ...

    async def recent(self) -> list[Job]: ...

    async def running(self) -> list[Job]: ...

    async def get(self, ids: list[str]) -> list[Job]: ...

    async def claim(self, job: Job) -> bool:
        """Turns a waiting job into a running one, with these details. False if it was not."""
        ...

    async def change(self, job_id: str, details: Details) -> bool:
        """Gives a running job other details. False if it had ended."""
        ...

    async def release(self, job_id: str) -> None:
        """Back to waiting: it could not be started."""
        ...

    async def close(self, job_id: str, status: str, result: str = "") -> bool:
        """Ends a running job, or drops a waiting one. False if it had already ended."""
        ...

    async def note(self, job_id: str, progress: str) -> None: ...

    async def show(self, job_id: str, steps: list[Step]) -> None:
        """The way of a question so far. Only for showing."""
        ...

    async def checked(self, job_id: str, at: datetime, next_at: datetime) -> None:
        """For showing. Only a regular check also goes by it, so that none is made twice."""
        ...

    async def ran(self, job_id: str, result: str) -> None:
        """Keeps the latest result of a job that goes on."""
        ...

    async def looked(self, job_id: str, at: datetime, told: str) -> bool:
        """A regular check worked. `told` is all that the user knows by now. False if the job
        was stopped meanwhile."""
        ...

    async def missed(self, job_id: str) -> int:
        """A regular check failed. Returns how many did in a row."""
        ...

    async def seen(self, ids: list[str]) -> None: ...

    async def claim_message(
        self, job_id: str, person: Person, step: int, text: str, at: datetime
    ) -> bool:
        """Notes that this is about to be sent. True once per person and step, and only while
        the job is running: whoever gets True may send it, and nobody else ever will."""
        ...

    async def settle_message(
        self, job_id: str, person: Person, step: int, state: MessageState, note: str = ""
    ) -> None: ...

    async def add_replies(self, job_id: str, person: Person, replies: list[ChatMessage]) -> None:
        """Keeps those that are new."""
        ...


class JobRegistryPort(Protocol):
    """Every user's running jobs. Only for the scheduler, never for showing to anyone."""

    @property
    def configured(self) -> bool: ...

    async def running(self) -> list[Job]: ...

    async def owner(self, job_id: str) -> str | None: ...


class SchedulerPort(Protocol):
    """Wakes the jobs up at the right moments, also after a restart."""

    def require_ready(self) -> None: ...

    async def start(self, job: Job) -> None:
        """Does nothing if it is already under way."""
        ...

    async def cancel(self, job: Job) -> None: ...

    async def wake(self, job: Job) -> None:
        """Has it looked at now. If that fails, its next look comes by itself."""
        ...


class ChatsPort(Protocol):
    async def send(self, chat_id: str, text: str) -> None:
        """Raises Refused if it was certainly not sent, and anything else if that is unclear."""
        ...

    async def messages(self, chat_id: str, since: datetime) -> list[ChatMessage]:
        """Oldest first."""
        ...


class MessengerPort(Protocol):
    def open(self) -> AbstractAsyncContextManager[ChatsPort]: ...


class RecordPort(Protocol):
    async def state(self, watch: Watch) -> RecordState: ...


class NewsPort(Protocol):
    async def __call__(self, request: str, told: str, found: str) -> str:
        """What of `found` the user asked for and does not know yet, or "" if there is nothing."""
        ...


class SummaryPort(Protocol):
    async def __call__(self, job: Job) -> str:
        """What the replies say, in a few lines."""
        ...
