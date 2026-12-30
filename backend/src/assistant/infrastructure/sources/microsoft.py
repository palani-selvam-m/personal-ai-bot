"""Microsoft sign-in (authorization code with PKCE) and read-only Outlook mail."""

import asyncio
import base64
import hashlib
import secrets
import threading
import time
from urllib.parse import urlencode

import httpx
from langchain_core.tools import BaseTool, tool

from assistant.config import Settings
from assistant.domain.entities.identity import Login
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.gmail import header_lines

GRAPH = "https://graph.microsoft.com/v1.0"
LOGIN_SCOPES = "openid profile User.Read"
MAIL_SCOPES = "offline_access User.Read Mail.Read"
MAX_THREAD_CHARS = 12000
# These accept accounts from any organisation, so an address from them proves too little.
SHARED_TENANTS = {"", "common", "organizations", "consumers"}


class SignInEnded(DomainError):
    """The refresh token no longer works, so the user has to sign in again."""


class MicrosoftClient:
    """The app registration in the company's Microsoft Entra."""

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport

    @property
    def configured(self) -> bool:
        s = self._settings
        return bool(s.ms_client_id and s.ms_client_secret) and (
            s.ms_tenant_id.lower() not in SHARED_TENANTS
        )

    def http(self) -> httpx.Client:
        return httpx.Client(transport=self._transport, timeout=30)

    def _url(self, endpoint: str) -> str:
        return f"https://login.microsoftonline.com/{self._settings.ms_tenant_id}/oauth2/v2.0/{endpoint}"

    def authorization_url(self, scopes: str, **extra: str) -> tuple[str, str, str]:
        """Returns the sign-in page, the state of this attempt and its PKCE verifier."""
        if not self.configured:
            raise DomainError("Set MS_TENANT_ID, MS_CLIENT_ID and MS_CLIENT_SECRET in .env.")
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode()).digest()
        query = {
            "client_id": self._settings.ms_client_id,
            "response_type": "code",
            "redirect_uri": self._settings.ms_redirect_uri,
            "scope": scopes,
            "state": state,
            "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
            "code_challenge_method": "S256",
            **extra,
        }
        return f"{self._url('authorize')}?{urlencode(query)}", state, verifier

    def token(self, data: dict) -> dict:
        data = {
            **data,
            "client_id": self._settings.ms_client_id,
            "client_secret": self._settings.ms_client_secret,
        }
        with self.http() as http:
            response = http.post(self._url("token"), data=data)
        if response.status_code == 400 and '"invalid_grant"' in response.text.replace(" ", ""):
            raise SignInEnded("The Microsoft sign-in ended. Connect again.")
        if response.status_code != 200:
            raise DomainError(f"Microsoft sign-in failed ({response.status_code}). Connect again.")
        return response.json()

    def exchange(self, code: str, verifier: str) -> dict:
        return self.token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self._settings.ms_redirect_uri,
                "code_verifier": verifier,
            }
        )

    def get(self, access_token: str, path: str, params: dict | None = None) -> dict:
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Prefer": 'outlook.body-content-type="text"',
        }
        with self.http() as http:
            response = http.get(f"{GRAPH}{path}", params=params, headers=headers)
        if response.status_code != 200:
            raise DomainError(f"Microsoft Graph refused the request ({response.status_code}).")
        return response.json()

    def account(self, access_token: str) -> Login:
        """The sign-in name in it is one that only the company's administrator can set."""
        me = self.get(access_token, "/me")
        return Login("microsoft", me["id"], me["userPrincipalName"].lower())


class MicrosoftLogin:
    """App sign-in with a company Microsoft account. Asks for no mail."""

    def __init__(self, client: MicrosoftClient) -> None:
        self._client = client
        self._pending: dict[str, str] = {}

    def start(self, email: str = "") -> tuple[str, str]:
        hint = {"login_hint": email} if email else {"prompt": "select_account"}
        url, state, verifier = self._client.authorization_url(LOGIN_SCOPES, **hint)
        self._pending[state] = verifier
        return url, state

    def pending(self, state: str) -> bool:
        return state in self._pending

    def finish(self, state: str, code: str) -> Login:
        verifier = self._pending.pop(state, None)
        if verifier is None:
            raise DomainError("Unknown or expired sign-in attempt. Start again.")
        return self._client.account(self._client.exchange(code, verifier)["access_token"])


class Outlook:
    """One user's mailbox, read-only."""

    def __init__(self, client: MicrosoftClient, tokens: TokenStore) -> None:
        self._client = client
        self._tokens = tokens
        self._pending: dict[str, str] = {}
        self._lock = threading.Lock()  # a refresh replaces the stored token

    @property
    def configured(self) -> bool:
        return self._client.configured

    @property
    def connected(self) -> bool:
        return self._tokens.load("outlook") is not None

    @property
    def broken(self) -> bool:
        """Microsoft no longer accepts the sign-in, so only the user can repair it."""
        return self._tokens.load("outlook_broken") is not None

    @property
    def account(self) -> str:
        return (self._tokens.load("outlook") or {}).get("email", "")

    def authorization_url(self) -> str:
        url, state, verifier = self._client.authorization_url(MAIL_SCOPES, prompt="select_account")
        self._pending[state] = verifier
        return url

    def pending(self, state: str) -> bool:
        return state in self._pending

    def finish(self, state: str, code: str) -> None:
        verifier = self._pending.pop(state, None)
        if verifier is None:
            raise DomainError("Unknown or expired sign-in attempt. Start again.")
        body = self._client.exchange(code, verifier)
        if "mail.read" not in body.get("scope", "").lower() or not body.get("refresh_token"):
            raise DomainError("Permission to read mail was not given. Try again and allow it.")
        self._save(body, self._client.account(body["access_token"]).email)

    def disconnect(self) -> None:
        self._tokens.delete("outlook")
        self._tokens.delete("outlook_broken")

    def _save(self, body: dict, email: str, refresh_token: str = "") -> None:
        self._tokens.save(
            "outlook",
            {
                "email": email,
                "access_token": body["access_token"],
                "refresh_token": body.get("refresh_token") or refresh_token,
                "expires_at": time.time() + int(body.get("expires_in") or 3600),
            },
        )
        if self.broken:
            self._tokens.delete("outlook_broken")

    def _access_token(self) -> str:
        with self._lock:
            saved = self._tokens.load("outlook")
            if saved is None:
                raise DomainError("Outlook is not connected.")
            if saved["expires_at"] - 60 < time.time():
                saved = self._tokens.load("outlook", fresh=True)  # renewed elsewhere?
                if saved is None:
                    raise DomainError("Outlook is not connected.")
            if saved["expires_at"] - 60 > time.time():
                return saved["access_token"]
            try:
                body = self._client.token(
                    {"grant_type": "refresh_token", "refresh_token": saved["refresh_token"]}
                )
            except SignInEnded:
                self.disconnect()
                self._tokens.save("outlook_broken", {"since": int(time.time())})
                raise
            self._save(body, saved["email"], saved["refresh_token"])
            return body["access_token"]

    def _search(self, query: str, max_results: int) -> list[dict]:
        params = {
            "$top": max(1, min(max_results, 25)),
            "$select": "subject,from,receivedDateTime,bodyPreview,conversationId",
        }
        # Graph cannot sort a search, so only the plain listing asks for newest first.
        if query.strip():
            params["$search"] = '"' + query.replace('"', " ") + '"'
        else:
            params["$orderby"] = "receivedDateTime desc"
        found = self._client.get(self._access_token(), "/me/messages", params)["value"]
        return [
            {
                "thread_id": m["conversationId"],
                "from": _sender(m),
                "subject": m.get("subject"),
                "date": m.get("receivedDateTime"),
                "snippet": m.get("bodyPreview", ""),
            }
            for m in found
        ]

    def _read(self, thread_id: str) -> str:
        escaped = thread_id.replace("'", "''")
        params = {
            "$filter": f"conversationId eq '{escaped}'",
            "$select": "subject,from,receivedDateTime,body",
            "$top": 25,
        }
        found = self._client.get(self._access_token(), "/me/messages", params)["value"]
        parts = [
            f"From: {_sender(m)}\nDate: {m.get('receivedDateTime')}\n"
            f"Subject: {m.get('subject')}\n{m.get('body', {}).get('content', '')}"
            for m in sorted(found, key=lambda m: m.get("receivedDateTime", ""))
        ]
        return "\n\n---\n\n".join(parts)[-MAX_THREAD_CHARS:]

    def tools(self) -> list[BaseTool]:
        @tool(response_format="content_and_artifact")
        async def outlook_search(query: str = "", max_results: int = 10):
            """Search the user's Outlook mail. `query` uses Outlook search syntax, for example
            `from:client.com`, `subject:invoice` or `received>=2026-01-31`.
            Empty lists the newest."""
            try:
                found = await asyncio.to_thread(self._search, query, max_results)
            except Exception as error:
                return f"Outlook search failed: {error}", None
            return found, [_record(m) for m in found]

        @tool(response_format="content_and_artifact")
        async def outlook_read_thread(thread_id: str):
            """Read the text of one Outlook conversation found by outlook_search."""
            try:
                text = await asyncio.to_thread(self._read, thread_id)
            except Exception as error:
                return f"Reading the conversation failed: {error}", None
            return text, [_record(header_lines(text))]

        return [outlook_search, outlook_read_thread]


def _record(mail: dict) -> dict:
    return {
        "title": mail.get("subject") or "(no subject)",
        "detail": " · ".join(str(v) for v in (mail.get("from"), mail.get("date")) if v),
    }


def _sender(message: dict) -> str:
    address = (message.get("from") or {}).get("emailAddress", {})
    return f"{address.get('name', '')} <{address.get('address', '')}>"
