"""App sign-in with Google. Asks only for the email address, not for any mail."""

from google.auth.transport.requests import Request
from google.oauth2 import id_token
from google_auth_oauthlib.flow import Flow

from assistant.config import Settings
from assistant.domain.entities.identity import Login
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.connection_config import ConnectionConfig
from assistant.infrastructure.sources.google_flow import google_flow

SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email"]


class GoogleLogin:
    def __init__(self, settings: Settings, config: ConnectionConfig) -> None:
        self._settings = settings
        self._config = config
        self._pending: dict[str, Flow] = {}

    def start(self, email: str = "") -> tuple[str, str]:
        """Returns Google's sign-in page and the state that identifies this attempt."""
        flow = google_flow(self._settings, self._config, SCOPES)
        hint = {"login_hint": email} if email else {"prompt": "select_account"}
        url, state = flow.authorization_url(**hint)
        self._pending[state] = flow
        return url, state

    def pending(self, state: str) -> bool:
        return state in self._pending

    def finish(self, state: str, code: str) -> Login:
        """Returns the account Google vouches for."""
        flow = self._pending.pop(state, None)
        if flow is None:
            raise DomainError("Unknown or expired sign-in attempt. Start again.")
        flow.fetch_token(code=code)
        claims = id_token.verify_oauth2_token(
            flow.credentials.id_token,
            Request(),
            self._config.google()[0],
            clock_skew_in_seconds=10,
        )
        if not claims.get("email_verified"):
            raise DomainError("Google has not verified that email address.")
        return Login("google", claims["sub"], claims["email"].lower())
