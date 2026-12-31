from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.token_store import TokenStore

NOT_HERE = "This is the same for everyone, so it is set in .env by the person running the app."


class ConnectionConfig:
    """Connection details entered in the UI (stored encrypted), falling back to .env."""

    def __init__(self, settings: Settings, store: TokenStore) -> None:
        self._settings = settings
        self._store = store

    def google(self) -> tuple[str, str]:
        saved = self._store.load("google") or {}
        return (
            saved.get("client_id") or self._settings.google_client_id,
            saved.get("client_secret") or self._settings.google_client_secret,
        )

    def save_google(self, client_id: str, client_secret: str) -> None:
        self._store.save(
            "google",
            {"client_id": client_id.strip(), "client_secret": client_secret.strip()},
        )
        self._store.delete("gmail")  # a sign-in belongs to the client that created it

    def erp(self) -> dict:
        saved = self._store.load("erp") or {}
        url = saved.get("url")
        return {
            "url": url or self._settings.erp_mcp_url,
            # A token from .env is only ever sent to the URL from .env.
            "token": saved.get("token", "") if url else self._settings.erp_mcp_token,
        }

    def save_erp(self, url: str, token: str) -> None:
        url, token = url.strip(), token.strip()
        if not url.startswith(("http://", "https://")):
            raise DomainError("The ERP MCP URL must start with http:// or https://.")
        saved = self._store.load("erp") or {}
        same = saved.get("url") == url
        self._store.save(
            "erp",
            {
                "url": url,
                "token": token or (saved.get("token", "") if same else ""),
            },
        )

    def delete_erp(self) -> None:
        self._store.delete("erp")


class UserConnectionConfig(ConnectionConfig):
    """The same servers, without the fixed ERP token.

    A fixed token is one ERP account, so sharing it would show every user that account's data.
    """

    def erp(self) -> dict:
        return {**super().erp(), "token": ""}

    # The servers belong to everyone. A false ERP could even confirm a false identity.

    def save_erp(self, url: str, token: str) -> None:
        raise DomainError(NOT_HERE)

    def save_google(self, client_id: str, client_secret: str) -> None:
        raise DomainError(NOT_HERE)

    def delete_erp(self) -> None:
        raise DomainError(NOT_HERE)
