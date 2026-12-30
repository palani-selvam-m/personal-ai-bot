import socket
import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from assistant import container
from assistant.domain.entities.identity import Identity

HERE = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "", None}
SECRETS = (
    "OPENAI_API_KEY", "TYPESAFE_API_KEY", "ERP_MCP_TOKEN", "DATABASE_URL",
    "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY",
)  # fmt: skip


class RealServiceError(BaseException):
    """Not an Exception, so that no error handling in the app can hide it."""


@pytest.fixture(autouse=True)
def no_local_teams_install(monkeypatch, tmp_path):
    """Tests must not pick up a real Teams MCP installed under vendor/."""
    monkeypatch.setenv("TEAMS_MCP_DEFAULT", str(tmp_path / "missing.js"))


@pytest.fixture(autouse=True)
def nothing_outside_this_computer(monkeypatch):
    """No test may reach OpenAI, Jev, the ERP, Teams or mail: they cost money or hold real data."""
    for name in SECRETS:
        monkeypatch.delenv(name, raising=False)
    find, connect = socket.getaddrinfo, socket.socket.connect

    def check(host):
        host = host.decode() if isinstance(host, bytes) else host
        if host not in HERE:
            tried.append(host)
            raise RealServiceError(f"A test tried to reach {host}. Use a stand-in.")

    def getaddrinfo(host, *args, **kwargs):
        check(host)
        return find(host, *args, **kwargs)

    def guarded_connect(self, address):
        if isinstance(address, tuple):
            check(address[0])
        return connect(self, address)

    tried: list[str] = []
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    yield
    assert not tried, f"A test tried to reach {tried}. Use a stand-in."


class MemoryVault:
    """Like Vault. What is saved stays for the whole test, also when the app is built again."""

    configured = False

    def __init__(self):
        self.people, self.accounts, self.values, self.addresses = {}, {}, {}, {}

    def rows(self, owner, fresh=False):
        return {name: value for (who, name), value in self.values.items() if who == owner}

    def save(self, owner, name, value):
        self.values[owner, name] = value

    def delete(self, owner, name):
        self.values.pop((owner, name), None)

    def join(self, address, **values):
        """Someone the ERP has confirmed. Returns the ID of their identity."""
        user_id = str(uuid.uuid5(uuid.NAMESPACE_URL, address))
        start = {"employee_id": f"E-{address}", "email": address, "name": address.split("@")[0]}
        start |= {"checked_at": datetime.now(UTC)}
        self.people.setdefault(user_id, Identity(user_id, **{**start, **values}))
        return user_id

    def identity(self, user_id, fresh=False):
        return self.people.get(user_id)

    def opened_by(self, login):
        found = self.accounts.get((login.provider, login.subject))
        return found and self.people[found[0]]

    def _where(self, **values):
        people = self.people.values()
        return next((p for p in people if all(getattr(p, k) == v for k, v in values.items())), None)

    def of_employee(self, employee):
        return self._where(employee_id=employee.id)

    def of_erp_user(self, email):
        return self._where(email=email)

    def from_before(self, login):
        return self.people.get(self.addresses.get(login.email))

    def confirm(self, user_id, employee, login):
        user_id = user_id or str(uuid.uuid4())
        self.people[user_id] = replace(
            self.people.get(user_id) or Identity(user_id),
            employee_id=employee.id, email=employee.email, name=employee.name,
            active=True, confirm_again=False, checked_at=datetime.now(UTC),
        )  # fmt: skip
        if login:
            self.signed_in(user_id, login)
        return self.people[user_id]

    def signed_in(self, user_id, login):
        self.accounts[login.provider, login.subject] = user_id, login.email

    def end(self, user_id, *, active):
        self.people[user_id] = replace(self.people[user_id], active=active, confirm_again=True)

    def logins(self, user_id):
        return [email for who, email in self.accounts.values() if who == user_id]

    def finish_setup(self, user_id):
        self.people[user_id] = replace(self.people[user_id], setup_done=True)

    def close(self):
        pass


@pytest.fixture(autouse=True)
def vault(monkeypatch):
    """The unit tests need no database. The integration tests check the real one."""
    memory = MemoryVault()
    monkeypatch.setattr(container, "Vault", lambda url: memory)
    return memory


def pytest_report_header():
    return "Tests use stand-ins only: no AI, ERP, Teams or mail is called."
