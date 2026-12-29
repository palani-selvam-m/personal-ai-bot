from assistant.infrastructure.security.token_store import TokenStore

MAX_AGE_SECONDS = 30 * 24 * 3600


class Sessions:
    """Signed-in users, kept in an encrypted cookie so that there is nothing to store."""

    def __init__(self, store: TokenStore) -> None:
        self._store = store

    def create(self, email: str) -> str:
        return self._store.seal(email)

    def email(self, cookie: str) -> str | None:
        return self._store.unseal(cookie, MAX_AGE_SECONDS) if cookie else None
