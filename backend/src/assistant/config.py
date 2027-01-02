from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", extra="ignore")

    # The address of the app on the internet, when it is hosted. Empty: only this computer.
    public_url: str = ""
    frontend_origin: str = "http://localhost:5173"
    pages_dir: Path = ROOT_DIR / "frontend/dist"  # built pages, served when hosted
    # The floating robot for colleagues, made with "npm run build" in desktop/.
    installer: Path = ROOT_DIR / "desktop/dist/Autobot-Setup.exe"
    company_name: str = ""  # shown at the top of the page
    data_dir: Path = BACKEND_DIR / "data"
    # Sign-in with the ERP, the setup page and per-user connections. Off: one user, no login.
    onboarding_enabled: bool = False
    # Who may open the team chart: ERP emails, comma separated. Empty: everyone who is signed in.
    admin_emails: str = ""

    # Who answers. Gemini is for trying things out: on its free plan Google may read and keep
    # what is sent, and the latest facts and playbooks are used, not the closest.
    ai_provider: Literal["openai", "gemini"] = "openai"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    openai_api_key: str = ""
    openai_model: str = "gpt-6-luna"
    openai_embedding_model: str = "text-embedding-3-small"  # 1536 numbers, as in the database
    typesafe_api_key: str = ""
    jev_model: str = "jev-latest"

    # PostgreSQL with pgvector. Without it, nothing is remembered.
    database_url: str = ""
    # Encrypts the connections, knowledge and chats kept there. Losing it loses them.
    # Without it: the key in data/secret.key.
    encryption_key: str = ""

    # Deletes what is older than it is kept, once a day. Off: the log only says how much that is.
    cleanup_enabled: bool = False

    # How much of a chat goes along with a question, in tokens (about 4 characters each). What no
    # longer fits is in the chat's notes. More costs more with every question.
    chat_tokens: int = Field(default=12_000, ge=2_000)
    # Notes about chats, so that a matter can be picked up later: written once a chat has been quiet
    # for so long, and kept for so long after they last changed.
    notes_after_minutes: int = Field(default=60, ge=5)
    notes_keep_days: int = Field(default=180, ge=1)

    # Langfuse, for charts of the AI calls: only names, times, tokens and cost are sent. Optional.
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = "https://cloud.langfuse.com"  # the EU region

    # Follow-ups. Without an address, a small Temporal server is started inside the app.
    timezone: str = "Asia/Kolkata"
    temporal_address: str = ""
    temporal_port: int = 7239

    # Microsoft app registration, for office accounts. The tenant must be the company's own.
    ms_tenant_id: str = ""
    ms_client_id: str = ""
    ms_client_secret: str = ""
    ms_redirect_uri: str = "http://localhost:8000/api/connections/outlook/callback"

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/connections/gmail/callback"
    # Google Pub/Sub, which tells the app of new mail. Without all three, nobody is told of it.
    google_pubsub_topic: str = ""
    google_pubsub_subscription: str = ""
    google_pubsub_key_file: Path | None = None

    erp_redirect_uri: str = "http://localhost:8000/api/connections/erp/callback"
    # Made by an ERP administrator, for an address where the ERP lets no app register itself.
    erp_client_id: str = ""
    erp_client_secret: str = ""
    erp_mcp_url: str = ""
    erp_mcp_token: str = ""
    erp_mcp_command: str = ""
    erp_mcp_args: list[str] = []

    # For one question that is passed along the Team Chart. Who is left out is named.
    max_ai_calls: int = 200
    teams_mcp_path: str = ""
    # Used when TEAMS_MCP_PATH is not set and the MCP has been installed here.
    teams_mcp_default: Path = ROOT_DIR / "vendor/msteams-personal-mcp/src/index.js"

    def for_hosting(self) -> Self:
        """With PUBLIC_URL, every address follows it. Refuses to be hosted unsafely."""
        if not self.public_url.strip():
            return self
        url = self.public_url.strip().rstrip("/")
        parts = urlsplit(url)
        problems = [
            why
            for wrong, why in (
                (
                    parts.scheme != "https" or not parts.netloc or parts.path or parts.query,
                    "PUBLIC_URL must look like https://agent.example.com.",
                ),
                (
                    not self.onboarding_enabled,
                    "Set ONBOARDING_ENABLED=true: without sign-in, anyone could read your data.",
                ),
                (
                    not self.admin_emails.strip(" ,"),
                    "Set ADMIN_EMAILS to those who may change the team chart, or * for everyone.",
                ),
                (
                    not (self.pages_dir / "index.html").is_file(),
                    "Build the pages first: npm run build, in frontend/.",
                ),
            )
            if wrong
        ]
        if problems:
            raise ValueError("The app cannot be hosted yet. " + " ".join(problems))
        connections = f"{url}/api/connections"
        return self.model_copy(
            update={
                "public_url": url,
                "frontend_origin": url,
                "google_redirect_uri": f"{connections}/gmail/callback",
                "ms_redirect_uri": f"{connections}/outlook/callback",
                "erp_redirect_uri": f"{connections}/erp/callback",
            }
        )

    @property
    def erp_client(self) -> tuple[str, str]:
        return self.erp_client_id, self.erp_client_secret

    def teams_script(self) -> str:
        if self.teams_mcp_path:
            return self.teams_mcp_path
        return str(self.teams_mcp_default) if self.teams_mcp_default.is_file() else ""
