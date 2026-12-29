"""Decides whose identity a sign-in opens. The ERP has the last word, and no model takes part."""

from assistant.application.ports.identities import IdentityStore
from assistant.domain.entities.identity import Employee, Identity, Login
from assistant.domain.errors import DomainError

NOT_FOUND = (
    "This ERP account has no employee record, so there is no assistant for it. "
    "Sign in to the ERP with your own employee account."
)
NOT_ACTIVE = "The ERP says that this employee is not active, so the assistant cannot be used."
SOMEONE_ELSE = "That is another employee's ERP account. Sign in to the ERP with your own."


class ConfirmIdentity:
    def __init__(self, store: IdentityStore) -> None:
        self._store = store

    def __call__(
        self, employee: Employee | None, login: Login | None = None, user: Identity | None = None
    ) -> Identity:
        """`login` for someone signing in, `user` for someone who is signed in already.

        Nothing is saved when it refuses, except that someone is no longer active.
        """
        if not login and not user:
            raise DomainError("Sign in first.")
        if employee is None:
            raise DomainError(NOT_FOUND)
        known = self._store.of_employee(employee)
        if not employee.active:
            if known:
                self._store.end(known.id, active=False)
            raise DomainError(NOT_ACTIVE)
        expected = user or (login and self._store.opened_by(login))
        if expected and expected.employee_id != employee.id:
            raise DomainError(SOMEONE_ELSE)
        if known is None:
            if self._store.of_erp_user(employee.email):
                raise DomainError(
                    "This ERP account belonged to another employee record before. "
                    "Ask the person who runs this app to sort it out."
                )
            known = login and self._store.from_before(login)
        return self._store.confirm(known.id if known else "", employee, login)
