import asyncio
import base64
import os
from functools import partial
from threading import Lock

import httplib2
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from langchain_core.tools import BaseTool, tool

from assistant.config import Settings
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.connection_config import ConnectionConfig
from assistant.infrastructure.security.token_store import TokenStore

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
MAX_THREAD_CHARS = 12000
TIMEOUT = 15  # seconds; the library default is a minute or more, which would freeze an answer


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

    def authorization_url(self) -> str:
        if not self.configured:
            raise DomainError("Enter the Google client ID and secret first.")
        redirect = self._settings.google_redirect_uri
        if redirect.startswith("http://localhost"):
            os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")
        client_id, client_secret = self._config.google()
        flow = Flow.from_client_config(
            {
                "web": {
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                }
            },
            scopes=SCOPES,
            redirect_uri=redirect,
        )
        url, state = flow.authorization_url(access_type="offline", prompt="consent")
        self._pending[state] = flow
        return url

    def finish(self, state: str, code: str) -> None:
        flow = self._pending.pop(state, None)
        if flow is None:
            raise DomainError("Unknown or expired sign-in attempt. Start again.")
        flow.fetch_token(code=code)
        self._save(flow.credentials)

    def disconnect(self) -> None:
        self._tokens.delete("gmail")

    def _save(self, credentials: Credentials) -> None:
        self._tokens.save(
            "gmail",
            {"token": credentials.token, "refresh_token": credentials.refresh_token},
        )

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
            credentials = Credentials(
                token=saved["token"],
                refresh_token=saved["refresh_token"],
                token_uri="https://oauth2.googleapis.com/token",
                client_id=client_id,
                client_secret=client_secret,
                scopes=SCOPES,
            )
            # The stored access token has no expiry attached, so refresh before first use.
            credentials.refresh(partial(Request(), timeout=TIMEOUT))
            self._save(credentials)
            self._credentials = credentials
            return credentials

    def _service(self):
        # One connection per call: httplib2 cannot be shared between threads.
        http = AuthorizedHttp(self._signed_in(), http=httplib2.Http(timeout=TIMEOUT))
        return build("gmail", "v1", http=http, cache_discovery=False)

    def _search(self, query: str, max_results: int) -> list[dict]:
        service = self._service()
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
        thread = self._service().users().threads().get(userId="me", id=thread_id).execute()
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

    def tools(self) -> list[BaseTool]:
        @tool
        async def gmail_search(query: str, max_results: int = 10) -> list[dict] | str:
            """Search the user's Gmail threads. `query` uses Gmail search syntax,
            for example `newer_than:7d`, `from:client.com` or `subject:invoice`."""
            try:
                return await asyncio.to_thread(self._search, query, max_results)
            except Exception as error:
                return f"Gmail search failed: {error}"

        @tool
        async def gmail_read_thread(thread_id: str) -> str:
            """Read the text of one Gmail thread found by gmail_search."""
            try:
                return await asyncio.to_thread(self._read, thread_id)
            except Exception as error:
                return f"Reading the thread failed: {error}"

        return [gmail_search, gmail_read_thread]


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
