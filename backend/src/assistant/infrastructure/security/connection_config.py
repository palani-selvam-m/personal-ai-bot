from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.token_store import TokenStore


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
        allowed = saved.get("allowed")
        if allowed is None:
            raw = self._settings.erp_mcp_allowed_tools
            allowed = [name.strip() for name in raw.split(",") if name.strip()]
        url = saved.get("url")
        return {
            "url": url or self._settings.erp_mcp_url,
            # A token from .env is only ever sent to the URL from .env.
            "token": saved.get("token", "") if url else self._settings.erp_mcp_token,
            "allowed": allowed,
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
                # A different server means the tool choice has to be made again.
                "allowed": saved.get("allowed", []) if same else [],
            },
        )

    def save_erp_tools(self, names: list[str]) -> None:
        saved = self._store.load("erp")
        if not saved:
            raise DomainError("Save the ERP MCP URL first.")
        self._store.save("erp", {**saved, "allowed": sorted(set(names))})

    def delete_erp(self) -> None:
        self._store.delete("erp")
