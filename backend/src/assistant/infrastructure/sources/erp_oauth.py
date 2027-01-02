"""OAuth sign-in to the ERP's MCP server: discovery, self-registration and PKCE."""

import base64
import hashlib
import secrets
import threading
import time
from urllib.parse import urlencode, urlsplit

import httpx

from assistant.domain.errors import DomainError
from assistant.infrastructure.security.token_store import TokenStore

LOCAL = {"localhost", "127.0.0.1"}


class ErpOAuth:
    def __init__(
        self,
        store: TokenStore,
        redirect_uri: str,
        transport: httpx.BaseTransport | None = None,
        client: tuple[str, str] = ("", ""),  # ID and secret, if an ERP administrator made one
    ) -> None:
        self._given = client
        self._store = store
        self._redirect_uri = redirect_uri
        self._transport = transport
        self._pending: dict[str, dict] = {}
        self._lock = threading.Lock()  # refresh tokens may only be used once

    def _http(self) -> httpx.Client:
        return httpx.Client(transport=self._transport, timeout=30, follow_redirects=False)

    def start(self, url: str) -> str:
        """Returns the ERP page where the user signs in."""
        server = self._discover(url)
        client = self._client(url, server)
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode()).digest()
        self._pending[state] = {"url": url, "verifier": verifier, "server": server}
        query = urlencode(
            {
                "response_type": "code",
                "client_id": client["client_id"],
                "redirect_uri": self._redirect_uri,
                "scope": "all",
                "state": state,
                "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
                "code_challenge_method": "S256",
                "resource": url,
            }
        )
        return f"{server['authorization_endpoint']}?{query}"

    def finish(self, state: str, code: str) -> None:
        pending = self._pending.pop(state, None)
        if pending is None:
            raise DomainError("This sign-in link has expired. Please start again.")
        client = self._store.load("erp_client")
        self._request_token(
            pending["url"],
            pending["server"],
            client,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self._redirect_uri,
                "code_verifier": pending["verifier"],
            },
        )

    def signed_in(self, url: str) -> bool:
        saved = self._store.load("erp_token")
        return bool(saved) and saved["url"] == url

    def access_token(self, url: str) -> str:
        """A valid token for this URL, or "" when not signed in."""
        with self._lock:
            saved = self._store.load("erp_token")
            if not saved or saved["url"] != url:
                return ""
            if saved["expires_at"] - 60 < time.time():
                saved = self._store.load("erp_token", fresh=True)  # renewed elsewhere?
                if not saved or saved["url"] != url:
                    return ""
            if saved["expires_at"] - 60 > time.time():
                return saved["access_token"]
            if not saved["refresh_token"]:
                raise DomainError("Your ERP session has expired. Please reconnect.")
            return self._request_token(
                url,
                saved["server"],
                self._store.load("erp_client"),
                {"grant_type": "refresh_token", "refresh_token": saved["refresh_token"]},
            )

    def sign_out(self) -> None:
        saved = self._store.load("erp_token")
        self._store.delete("erp_token")
        endpoint = saved and saved["server"].get("revocation_endpoint")
        if endpoint:
            try:
                with self._http() as http:
                    http.post(endpoint, data={"token": saved["refresh_token"]})
            except httpx.HTTPError:
                pass  # the local copy is already gone

    def forget(self) -> None:
        self.sign_out()
        self._store.delete("erp_client")

    def _discover(self, url: str) -> dict:
        parts = urlsplit(url)
        metadata = f"{parts.scheme}://{parts.netloc}/.well-known/oauth-authorization-server"
        with self._http() as http:
            response = http.get(metadata)
            # Frappe redirects this to another path. Only follow it on the same host.
            if response.is_redirect:
                target = str(response.url.join(response.headers["location"]))
                self._check_host(url, target)
                response = http.get(target)
        if response.status_code != 200:
            raise DomainError(f"The ERP offers no OAuth sign-in ({response.status_code}).")
        server = response.json()
        for name in ("authorization_endpoint", "token_endpoint", "registration_endpoint"):
            if not server.get(name):
                raise DomainError(f"The ERP sign-in details have no {name}.")
        for name, value in server.items():
            if name.endswith("_endpoint"):
                self._check_host(url, value)
        return server

    @staticmethod
    def _check_host(url: str, endpoint: str) -> None:
        """Codes and tokens only ever go to the host of the MCP URL, over HTTPS."""
        expected, actual = urlsplit(url), urlsplit(endpoint)
        secure = actual.scheme == "https" or actual.hostname in LOCAL
        if actual.hostname != expected.hostname or not secure:
            raise DomainError(f"The ERP points sign-in to an unexpected address: {endpoint}")

    def _client(self, url: str, server: dict) -> dict:
        if self._given[0]:
            client = {
                "url": url,
                "redirect_uri": self._redirect_uri,
                "client_id": self._given[0],
                "client_secret": self._given[1],
            }
            self._store.save("erp_client", client)
            return client
        saved = self._store.load("erp_client")
        if saved and saved["url"] == url and saved["redirect_uri"] == self._redirect_uri:
            return saved
        with self._http() as http:
            response = http.post(
                server["registration_endpoint"],
                json={
                    "client_name": "Autobot",
                    "redirect_uris": [self._redirect_uri],
                    "grant_types": ["authorization_code", "refresh_token"],
                    "response_types": ["code"],
                    "token_endpoint_auth_method": "client_secret_post",
                    "scope": "all",
                },
            )
        body = _json(response)
        if response.status_code not in (200, 201) or not body.get("client_id"):
            raise DomainError(f"The ERP refused to register this app: {response.text[:300]}")
        client = {
            "url": url,
            "redirect_uri": self._redirect_uri,
            "client_id": body["client_id"],
            "client_secret": body.get("client_secret", ""),
        }
        self._store.save("erp_client", client)
        return client

    def _request_token(self, url: str, server: dict, client: dict, data: dict) -> str:
        data = {**data, "client_id": client["client_id"]}
        if client["client_secret"]:
            data["client_secret"] = client["client_secret"]
        with self._http() as http:
            response = http.post(server["token_endpoint"], data=data)
        body = _json(response)
        if data["grant_type"] == "refresh_token" and body.get("error") == "invalid_grant":
            self._store.delete("erp_token")  # so that the screen offers Connect again
            raise DomainError("Your ERP session has expired. Please reconnect.")
        if response.status_code != 200 or not body.get("access_token"):
            raise DomainError(
                f"Couldn't sign in to the ERP. Please try again. ({response.status_code})"
            )
        self._store.save(
            "erp_token",
            {
                "url": url,
                "server": server,
                "access_token": body["access_token"],
                "refresh_token": body.get("refresh_token") or data.get("refresh_token", ""),
                "expires_at": time.time() + int(body.get("expires_in") or 3600),
            },
        )
        return body["access_token"]


def _json(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
