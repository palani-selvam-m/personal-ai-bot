import asyncio
import base64
import logging
from datetime import UTC, datetime
from functools import partial
from threading import Lock
from urllib.parse import quote

import httplib2
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from langchain_core.tools import BaseTool, tool

from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.connection_config import ConnectionConfig
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.google_flow import google_flow

READ = "https://www.googleapis.com/auth/gmail.readonly"
CHANGE = "https://www.googleapis.com/auth/gmail.modify"  # reads, sends and sorts, never erases
SCOPES = [CHANGE]
MAX_THREAD_CHARS = 12000
TIMEOUT = 15  # seconds; the library default is a minute or more, which would freeze an answer
log = logging.getLogger("assistant")


def _why(error: HttpError) -> str:
    reason = str(error.reason).lower()
    if "mail service not enabled" in reason:
        return (
            "This Google account doesn't have Gmail. Connect a different account."
        )
    if "has not been used in project" in reason or "disabled" in reason:
        return "The Gmail API is not switched on for this app. Contact your administrator."
    return (
        f"Google did not allow reading this mailbox ({error.status_code}). "
        "Contact your administrator."
    )


class Gmail:
    def __init__(self, settings: Settings, config: ConnectionConfig, tokens: TokenStore) -> None:
        self._settings = settings
        self._config = config
        self._tokens = tokens
        self._pending: dict[str, Flow] = {}
        self._credentials: Credentials | None = None
        self._lock = Lock()  # tools run in threads, several at once

    @property
    def configured(self) -> bool:
        return all(self._config.google())

    @property
    def connected(self) -> bool:
        return self._tokens.load("gmail") is not None

    @property
    def broken(self) -> bool:
        """Google no longer accepts the sign-in, so only the user can repair it."""
        return self._tokens.load("gmail_broken") is not None

    @property
    def can_change(self) -> bool:
        """Google allows more than reading. Sign-ins from before that was asked for do not."""
        return CHANGE in (self._tokens.load("gmail") or {}).get("scopes", [])

    @property
    def account(self) -> str:
        """The connected mail address, or ""."""
        return (self._tokens.load("gmail_account") or {}).get("email", "")

    def authorization_url(self) -> str:
        """Google's consent page, where the user picks which account to connect."""
        if not self.configured:
            raise DomainError("Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env.")
        flow = google_flow(self._settings, self._config, SCOPES)
        url, state = flow.authorization_url(access_type="offline", prompt="consent select_account")
        self._pending[state] = flow
        return url

    def finish(self, state: str, code: str) -> None:
        flow = self._pending.pop(state, None)
        if flow is None:
            raise DomainError("This sign-in link has expired. Please start again.")
        token = flow.fetch_token(code=code)
        given = token.get("scope", [])
        given = given.split() if isinstance(given, str) else given
        scopes = [scope for scope in (CHANGE, READ) if scope in given]
        if not scopes:
            raise DomainError("Mailbox permission is required. Sign in again and select Allow.")
        address = self._address(flow.credentials).lower()
        self._save(flow.credentials, scopes)
        self._credentials = None  # they may allow less than the new sign-in
        self._tokens.save("gmail_account", {"email": address})

    def disconnect(self) -> None:
        self._tokens.delete("gmail")
        self._tokens.delete("gmail_account")
        self._tokens.delete("gmail_broken")

    def _address(self, credentials: Credentials) -> str:
        service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        try:
            return service.users().getProfile(userId="me").execute()["emailAddress"]
        except HttpError as error:
            log.warning("Gmail refused: %s %s", error.status_code, error.reason)
            raise DomainError(_why(error)) from error

    def _save(self, credentials: Credentials, scopes: list[str]) -> None:
        self._tokens.save(
            "gmail",
            {
                "token": credentials.token,
                "refresh_token": credentials.refresh_token,
                "expiry": credentials.expiry.isoformat() if credentials.expiry else "",
                "scopes": scopes,
            },
        )
        if self.broken:
            self._tokens.delete("gmail_broken")

    def _signed_in(self) -> Credentials:
        """Credentials with a live access token, refreshed only when it has expired."""
        with self._lock:
            saved = self._tokens.load("gmail")
            if saved is None:
                raise DomainError("Gmail is not connected.")
            current = self._credentials
            if current and current.valid and current.refresh_token == saved["refresh_token"]:
                return current
            client_id, client_secret = self._config.google()
            # Renewing with more than was allowed would be refused.
            scopes = saved.get("scopes") or [READ]
            credentials = Credentials(
                token=saved["token"],
                refresh_token=saved["refresh_token"],
                token_uri="https://oauth2.googleapis.com/token",
                client_id=client_id,
                client_secret=client_secret,
                scopes=scopes,
                expiry=datetime.fromisoformat(saved["expiry"]) if saved.get("expiry") else None,
            )
            # Renew only when the access token has run out, or its expiry was never recorded.
            if not saved.get("expiry") or not credentials.valid:
                try:
                    credentials.refresh(partial(Request(), timeout=TIMEOUT))
                except RefreshError as error:
                    ended = "invalid_grant" in str(error)
                    if not ended and "unauthorized_client" not in str(error):
                        raise  # a passing fault: keep the sign-in
                    if ended:
                        self.disconnect()
                    # The other one was given to another Google client. It would work again if
                    # that client came back, so it is kept.
                    self._tokens.save("gmail_broken", {"since": datetime.now(UTC).isoformat()})
                    raise DomainError(
                        "Your Gmail session has expired. Please reconnect."
                    ) from error
                self._save(credentials, scopes)
            self._credentials = credentials
            return credentials

    def service(self):
        # One connection per call: httplib2 cannot be shared between threads.
        http = AuthorizedHttp(self._signed_in(), http=httplib2.Http(timeout=TIMEOUT))
        return build("gmail", "v1", http=http, cache_discovery=False)

    def _search(self, query: str, max_results: int) -> list[dict]:
        service = self.service()
        threads = service.users().threads()
        found = threads.list(userId="me", q=query, maxResults=min(max_results, 25)).execute()
        ids = [item["id"] for item in found.get("threads", [])]
        if not ids:
            return []

        def details(thread_id: str):
            return threads.get(
                userId="me",
                id=thread_id,
                format="metadata",
                metadataHeaders=["From", "Subject", "Date"],
            )

        fetched: dict[str, dict] = {}

        def keep(thread_id: str, thread: dict, error: Exception | None) -> None:
            if error is None:
                fetched[thread_id] = thread

        batch = service.new_batch_http_request(callback=keep)
        for thread_id in ids:
            batch.add(details(thread_id), request_id=thread_id)
        batch.execute()

        results = []
        for thread_id in ids:
            # Gmail may refuse part of a batch; ask again for those on their own.
            thread = fetched.get(thread_id) or details(thread_id).execute()
            last = thread["messages"][-1]
            results.append(
                {
                    "thread_id": thread_id,
                    "messages": len(thread["messages"]),
                    **_headers(last),
                    "snippet": last.get("snippet", ""),
                }
            )
        return results

    def _read(self, thread_id: str) -> str:
        thread = self.service().users().threads().get(userId="me", id=thread_id).execute()
        parts = []
        for message in thread["messages"]:
            headers = _headers(message)
            body = _plain_text(message["payload"]) or message.get("snippet", "")
            parts.append(
                f"From: {headers.get('from')}\nDate: {headers.get('date')}\n"
                f"Subject: {headers.get('subject')}\n{body}"
            )
        # Keep the newest messages when a thread is long.
        return "\n\n---\n\n".join(parts)[-MAX_THREAD_CHARS:]

    def link(self, thread_id: str) -> str:
        account = self.account
        user = f"?authuser={quote(account)}" if account else ""
        return f"https://mail.google.com/mail/{user}#all/{quote(thread_id)}"

    def _record(self, thread_id: str, headers: dict) -> dict:
        return {
            "title": headers.get("subject") or "(no subject)",
            "detail": " · ".join(str(v) for v in (headers.get("from"), headers.get("date")) if v),
            "url": self.link(thread_id),
        }

    def tools(self) -> list[BaseTool]:
        @tool(response_format="content_and_artifact")
        async def gmail_search(query: str, max_results: int = 10):
            """Search the user's Gmail threads. `query` uses Gmail search syntax,
            for example `newer_than:7d`, `from:client.com` or `subject:invoice`."""
            try:
                found = await asyncio.to_thread(self._search, query, max_results)
            except Exception as error:
                return f"Gmail search failed: {error}", None
            return found, [self._record(m["thread_id"], m) for m in found]

        @tool(response_format="content_and_artifact")
        async def gmail_read_thread(thread_id: str):
            """Read the text of one Gmail thread found by gmail_search."""
            try:
                text = await asyncio.to_thread(self._read, thread_id)
            except Exception as error:
                return f"Reading the thread failed: {error}", None
            return text, [self._record(thread_id, header_lines(text))]

        return [gmail_search, gmail_read_thread]


def header_lines(text: str) -> dict:
    """From, Date and Subject of the newest message in a thread's text."""
    last = text.split("\n\n---\n\n")[-1]
    found = (line.partition(": ") for line in last.splitlines()[:3])
    return {name.lower(): value for name, _, value in found if value}


def _headers(message: dict) -> dict:
    wanted = {"from", "subject", "date"}
    return {
        h["name"].lower(): h["value"]
        for h in message["payload"].get("headers", [])
        if h["name"].lower() in wanted
    }


def _plain_text(part: dict) -> str:
    if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
        data = part["body"]["data"]
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode(errors="replace")
    return "".join(_plain_text(child) for child in part.get("parts", []))
