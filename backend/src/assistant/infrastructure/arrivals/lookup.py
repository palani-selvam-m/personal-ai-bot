import hashlib
import hmac

from assistant.infrastructure.security.token_store import TokenStore


class MailLookup:
    """Turns a mail address into what the database knows it by. Without the app's key nobody can
    tell the address from it."""

    def __init__(self, store: TokenStore) -> None:
        self._store = store

    def __call__(self, address: str) -> str:
        said = f"mailbox:{address.strip().lower()}".encode()
        return hmac.new(self._store.key(), said, hashlib.sha256).hexdigest()
