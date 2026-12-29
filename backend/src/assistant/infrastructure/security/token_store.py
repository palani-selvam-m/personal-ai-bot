import json
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from assistant.domain.errors import DomainError


class TokenStore:
    """Encrypted token files in one folder. With a database, `VaultTokenStore` replaces the files.

    The key comes from ENCRYPTION_KEY, or else from a file made here.
    """

    def __init__(self, data_dir: Path, key: str = "") -> None:
        self._dir = data_dir
        self._key = key.strip()

    def key(self) -> bytes:
        if self._key:
            return self._key.encode()
        key_file = self._dir / "secret.key"
        if not key_file.exists():
            self._dir.mkdir(parents=True, exist_ok=True)
            key_file.write_bytes(Fernet.generate_key())
        return key_file.read_bytes()

    def _cipher(self) -> Fernet:
        try:
            return Fernet(self.key())
        except ValueError as error:
            raise DomainError(
                "ENCRYPTION_KEY is not valid. See README for how to make one."
            ) from error

    def seal(self, text: str) -> str:
        return self._cipher().encrypt(text.encode()).decode()

    def unseal(self, sealed: str, max_age: int) -> str | None:
        try:
            return self._cipher().decrypt(sealed.encode(), ttl=max_age).decode()
        except (InvalidToken, UnicodeError):
            return None

    def open(self, sealed: str) -> dict:
        return json.loads(self._cipher().decrypt(sealed.encode()))

    def _path(self, name: str) -> Path:
        return self._dir / f"{name}.token"

    def save(self, name: str, value: dict) -> None:
        encrypted = self._cipher().encrypt(json.dumps(value).encode())
        self._path(name).write_bytes(encrypted)

    def load(self, name: str, fresh: bool = False) -> dict | None:
        """`fresh`: not from what was read a moment ago. Used before a sign-in is renewed."""
        path = self._path(name)
        if not path.exists():
            return None
        return json.loads(self._cipher().decrypt(path.read_bytes()))

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)
