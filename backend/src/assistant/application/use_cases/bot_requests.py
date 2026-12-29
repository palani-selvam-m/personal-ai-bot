"""The one door between two people's bots.

`requester` and `owner` passed as the person acting must come from that person's sign-in,
never from a message or a model.
"""

from dataclasses import dataclass

from assistant.application.ports.requests import OrgDirectory, RequestStore, Responder
from assistant.domain.errors import DomainError
from assistant.domain.policies.access import Outcome, RequestType, decide


@dataclass(frozen=True)
class Reply:
    outcome: Outcome
    request_id: int | None = None  # set while waiting for the owner
    answer: str | None = None  # None: permitted, but no bot is connected to answer


class BotRequests:
    def __init__(
        self, org: OrgDirectory, store: RequestStore, responder: Responder | None = None
    ) -> None:
        self._org = org
        self._store = store
        self._responder = responder

    def check(self, requester: str, owner: str, request: str) -> Outcome:
        requester, owner = requester.strip().lower(), owner.strip().lower()
        outcome = Outcome.DENIED
        if request in set(RequestType) and requester != owner:
            try:
                kind = RequestType(request)
                relation = self._org.relation(requester, owner)
                outcome = decide(relation, kind, self._store.sharing(owner).get(kind))
            except Exception:
                outcome = Outcome.DENIED  # if the hierarchy cannot be read, nobody gets in
        return outcome

    async def send(self, requester: str, owner: str, request: str) -> Reply:
        requester, owner = requester.strip().lower(), owner.strip().lower()
        outcome = self.check(requester, owner, request)
        self._store.record(requester, owner, str(request), outcome)
        if outcome is Outcome.NEEDS_OWNER:
            kind = RequestType(request)
            return Reply(outcome, self._store.create_pending(requester, owner, kind))
        if outcome is Outcome.ALLOWED:
            return Reply(outcome, answer=await self._answer(requester, owner, RequestType(request)))
        return Reply(outcome)

    def resolve(self, owner: str, request_id: int, approve: bool) -> None:
        """The owner's click on Approve or Reject."""
        item = self._store.get(request_id)
        after = "approved" if approve else "rejected"
        if not item or item["owner"] != owner or not self._store.move(request_id, "pending", after):
            raise DomainError("That request is not waiting for you.")
        self._store.record(item["requester"], owner, item["request"], after)

    async def collect(self, requester: str, request_id: int) -> Reply:
        """The asker's bot picks up an approved answer, once."""
        item = self._store.get(request_id)
        if not item or item["requester"] != requester:
            raise DomainError("No such request.")
        if item["status"] == "pending":
            return Reply(Outcome.NEEDS_OWNER, request_id)
        owner, kind = item["owner"], RequestType(item["request"])
        # Teams and sharing may have changed while it waited.
        still = self.check(requester, owner, kind) is not Outcome.DENIED
        if not (still and self._store.move(request_id, "approved", "done")):
            return Reply(Outcome.DENIED)
        return Reply(Outcome.ALLOWED, answer=await self._answer(requester, owner, kind))

    async def _answer(self, requester: str, owner: str, request: RequestType) -> str | None:
        if self._responder is None:
            return None
        return await self._responder.answer(requester, owner, request)
