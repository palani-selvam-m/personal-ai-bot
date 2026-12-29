"""A key for each identity, so that one person's texts cannot be opened as another's."""

import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken

from assistant.domain.errors import DomainError
from assistant.infrastructure.security.token_store import TokenStore


class Cipher:
    def __init__(self, fernet: Fernet) -> None:
        self._fernet = fernet

    def seal(self, text: str) -> str:
        """Nothing stays nothing, so that "is there a text?" can be asked in the database."""
        return self._fernet.encrypt(text.encode()).decode() if text else ""

    def open(self, sealed: str) -> str:
        try:
            return self._fernet.decrypt(sealed.encode()).decode() if sealed else ""
        except (InvalidToken, UnicodeError) as error:
            raise DomainError(
                "A saved text could not be opened: it was saved with another key, or for someone "
                "else. Set ENCRYPTION_KEY in .env to the key it was saved with."
            ) from error


class KnowledgeKeys:
    """Made from the app's key, which is never in the database."""

    def __init__(self, store: TokenStore) -> None:
        self._store = store

    def of(self, user_id: str) -> Cipher:
        if not user_id:
            raise DomainError("It is not known whose text this is.")
        name = f"knowledge:{user_id}".encode()
        key = hmac.new(self._store.key(), name, hashlib.sha256).digest()
        return Cipher(Fernet(base64.urlsafe_b64encode(key)))
