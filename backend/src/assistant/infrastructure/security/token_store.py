import json
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


class TokenStore:
    """Encrypted token files in one folder: the app's own, or one user's."""

    def __init__(self, data_dir: Path) -> None:
        self._dir = data_dir

    def _cipher(self) -> Fernet:
        key_file = self._dir / "secret.key"
        if not key_file.exists():
            self._dir.mkdir(parents=True, exist_ok=True)
            key_file.write_bytes(Fernet.generate_key())
        return Fernet(key_file.read_bytes())

    def seal(self, text: str) -> str:
        return self._cipher().encrypt(text.encode()).decode()

    def unseal(self, sealed: str, max_age: int) -> str | None:
        try:
            return self._cipher().decrypt(sealed.encode(), ttl=max_age).decode()
        except (InvalidToken, UnicodeError):
            return None

    def _path(self, name: str) -> Path:
        return self._dir / f"{name}.token"

    def save(self, name: str, value: dict) -> None:
        encrypted = self._cipher().encrypt(json.dumps(value).encode())
        self._path(name).write_bytes(encrypted)

    def load(self, name: str) -> dict | None:
        path = self._path(name)
        if not path.exists():
            return None
        return json.loads(self._cipher().decrypt(path.read_bytes()))

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)
