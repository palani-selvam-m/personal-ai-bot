from typing import Protocol

from assistant.domain.policies.access import Relation, RequestType, Sharing


class OrgDirectory(Protocol):
    def relation(self, requester: str, owner: str) -> Relation | None:
        """None when neither is above the other, or either is unknown."""


class Responder(Protocol):
    """The owner's bot. It is only called once the request is permitted."""

    async def answer(self, requester: str, owner: str, request: RequestType) -> str: ...


class RequestStore(Protocol):
    def sharing(self, owner: str) -> dict[RequestType, Sharing]: ...

    def create_pending(self, requester: str, owner: str, request: RequestType) -> int: ...

    def get(self, request_id: int) -> dict | None: ...

    def move(self, request_id: int, before: str, after: str) -> bool:
        """Changes the status only if it is still `before`."""

    def record(self, requester: str, owner: str, request: str, outcome: str) -> None: ...
