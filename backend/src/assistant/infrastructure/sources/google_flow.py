import os

from google_auth_oauthlib.flow import Flow

from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.connection_config import ConnectionConfig


def google_flow(settings: Settings, config: ConnectionConfig, scopes: list[str]) -> Flow:
    """One Google OAuth client serves every user and both kinds of sign-in."""
    client_id, client_secret = config.google()
    if not (client_id and client_secret):
        raise DomainError("Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env.")
    redirect = settings.google_redirect_uri
    if redirect.startswith("http://localhost"):
        os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")
    # Google may return more or fewer scopes than asked for. Callers check what they need.
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
    return Flow.from_client_config(
        {
            "web": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        },
        scopes=scopes,
        redirect_uri=redirect,
    )
