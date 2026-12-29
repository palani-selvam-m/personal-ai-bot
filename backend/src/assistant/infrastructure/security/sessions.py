import json

from assistant.domain.entities.identity import Login
from assistant.infrastructure.security.token_store import TokenStore

MAX_AGE_SECONDS = 30 * 24 * 3600
CONFIRM_WITHIN = 3600  # seconds, from signing in until the ERP has confirmed who it is


class Sessions:
    """Encrypted cookies, so that there is nothing to store.

    One names the identity. The other only says that Google or Microsoft vouched for an account:
    it opens the step where the ERP confirms who that is, and nothing else.
    """

    def __init__(self, store: TokenStore) -> None:
        self._store = store

    def create(self, user_id: str) -> str:
        return self._store.seal(json.dumps({"user": user_id}))

    def user(self, cookie: str) -> str | None:
        found = self._read(cookie, MAX_AGE_SECONDS).get("user")
        return found if isinstance(found, str) else None

    def create_login(self, login: Login) -> str:
        return self._store.seal(
            json.dumps({"login": [login.provider, login.subject, login.email]})
        )

    def login(self, cookie: str) -> Login | None:
        found = self._read(cookie, CONFIRM_WITHIN).get("login")
        return Login(*found) if isinstance(found, list) else None

    def _read(self, cookie: str, max_age: int) -> dict:
        try:
            content = json.loads((cookie and self._store.unseal(cookie, max_age)) or "{}")
        except ValueError:
            return {}  # from an earlier version
        return content if isinstance(content, dict) else {}
