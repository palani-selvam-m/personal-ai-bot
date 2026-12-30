from typing import Protocol

from assistant.domain.entities.identity import Employee, Identity


class IdentityStore(Protocol):
    def identity(self, user_id: str, fresh: bool = False) -> Identity | None: ...

    def of_employee(self, employee: Employee) -> Identity | None: ...

    def of_erp_user(self, email: str) -> Identity | None: ...

    def from_before(self, email: str) -> Identity | None:
        """A user from before there were identities, known only by this address."""

    def confirm(self, user_id: str, employee: Employee) -> Identity:
        """Saves what the ERP said. An empty `user_id` makes a new identity."""

    def end(self, user_id: str, *, active: bool) -> None:
        """No longer an employee, or nobody the ERP can be asked about."""
