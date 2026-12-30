import json

from assistant.infrastructure.security.token_store import TokenStore

MAX_AGE_SECONDS = 30 * 24 * 3600


class Sessions:
    """Encrypted cookies that name the identity, so that there is nothing to store."""

    def __init__(self, store: TokenStore) -> None:
        self._store = store

    def create(self, user_id: str) -> str:
        return self._store.seal(json.dumps({"user": user_id}))

    def user(self, cookie: str) -> str | None:
        found = self._read(cookie, MAX_AGE_SECONDS).get("user")
        return found if isinstance(found, str) else None

    def _read(self, cookie: str, max_age: int) -> dict:
        try:
            content = json.loads((cookie and self._store.unseal(cookie, max_age)) or "{}")
        except ValueError:
            return {}  # from an earlier version
        return content if isinstance(content, dict) else {}
