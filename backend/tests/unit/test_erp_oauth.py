import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from assistant.domain.errors import DomainError
from assistant.infrastructure.security.token_store import TokenStore
from assistant.infrastructure.sources.erp_oauth import ErpOAuth

URL = "https://erp.example/api/method/mcp"
REDIRECT = "http://localhost:8000/api/connections/erp/callback"
SERVER = {
    "authorization_endpoint": "https://erp.example:443/authorize",
    "token_endpoint": "https://erp.example:443/token",
    "registration_endpoint": "https://erp.example:443/register",
}


class FakeErp:
    def __init__(self, server=SERVER, expires_in=3600):
        self.server, self.expires_in = server, expires_in
        self.registrations = 0
        self.token_requests = []

    def __call__(self, request):
        path = request.url.path
        if path.startswith("/.well-known"):
            return httpx.Response(301, headers={"location": "/metadata"})
        if path == "/metadata":
            return httpx.Response(200, json=self.server)
        if path == "/register":
            self.registrations += 1
            return httpx.Response(201, json={"client_id": "cid", "client_secret": "shh"})
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.token_requests.append(form)
        number = len(self.token_requests)
        return httpx.Response(
            200,
            json={
                "access_token": f"access-{number}",
                "refresh_token": f"refresh-{number}",
                "expires_in": self.expires_in,
            },
        )


def sign_in(tmp_path, erp):
    oauth = ErpOAuth(TokenStore(tmp_path), REDIRECT, httpx.MockTransport(erp))
    query = parse_qs(urlsplit(oauth.start(URL)).query)
    oauth.finish(query["state"][0], "the-code")
    return oauth, query


def test_sign_in_uses_pkce_and_stores_tokens_encrypted(tmp_path):
    erp = FakeErp()
    oauth, query = sign_in(tmp_path, erp)
    digest = hashlib.sha256(erp.token_requests[0]["code_verifier"].encode()).digest()
    assert query["code_challenge"][0] == base64.urlsafe_b64encode(digest).decode().rstrip("=")
    assert oauth.access_token(URL) == "access-1"
    assert oauth.access_token("https://other.example/mcp") == ""
    assert b"access-1" not in (tmp_path / "erp_token.token").read_bytes()
    oauth.start(URL)
    assert erp.registrations == 1


def test_a_client_made_by_an_administrator_is_used_instead_of_registering(tmp_path):
    erp, store = FakeErp(expires_in=30), TokenStore(tmp_path)
    store.save("erp_client", {"url": URL, "redirect_uri": REDIRECT, "client_id": "old"})
    oauth = ErpOAuth(store, REDIRECT, httpx.MockTransport(erp), client=("given", "secret"))
    query = parse_qs(urlsplit(oauth.start(URL)).query)
    oauth.finish(query["state"][0], "the-code")
    assert query["client_id"] == ["given"]
    assert oauth.access_token(URL) == "access-2"  # renewed with the same one
    sent = [(r["client_id"], r["client_secret"]) for r in erp.token_requests]
    assert sent == [("given", "secret")] * 2
    assert erp.registrations == 0


def test_expiring_token_is_refreshed(tmp_path):
    erp = FakeErp(expires_in=30)
    oauth, _ = sign_in(tmp_path, erp)
    assert oauth.access_token(URL) == "access-2"
    assert erp.token_requests[1]["refresh_token"] == "refresh-1"


@pytest.mark.parametrize("endpoint", ["https://evil.example/token", "http://erp.example/token"])
def test_sign_in_is_never_sent_elsewhere(tmp_path, endpoint):
    erp = FakeErp(server={**SERVER, "token_endpoint": endpoint})
    with pytest.raises(DomainError):
        sign_in(tmp_path, erp)
    assert erp.registrations == 0
