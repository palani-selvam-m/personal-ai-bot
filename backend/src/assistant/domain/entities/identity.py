from dataclasses import dataclass
from datetime import datetime

# The one user while sign-in is off. Has a row of its own in the database.
LOCAL_USER = "00000000-0000-0000-0000-000000000001"


@dataclass(frozen=True)
class Login:
    """An account that Google or Microsoft vouches for. It opens an identity, but is not one."""

    provider: str
    subject: str  # the provider's own ID of the account, which stays when the address changes
    email: str


@dataclass(frozen=True)
class Employee:
    """Who the ERP says is signed in to it."""

    id: str
    email: str  # their ERP user
    name: str
    active: bool


@dataclass(frozen=True)
class Identity:
    """One person. Everything they connect, teach and start belongs to `id`."""

    id: str
    employee_id: str = ""
    email: str = ""  # their ERP user, which the hierarchy knows them by
    name: str = ""
    active: bool = True
    confirm_again: bool = False  # the ERP can no longer be asked about them
    checked_at: datetime | None = None
    setup_done: bool = False

    @property
    def ready(self) -> bool:
        return bool(self.employee_id) and self.active and not self.confirm_again


SINGLE_USER = Identity(LOCAL_USER)
