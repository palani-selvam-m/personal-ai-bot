"""Temporal's own page, passed on for looking only. A stand-in answers in its place."""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tests.unit.company import ELI
from tests.unit.test_app import TUNNEL
from tests.unit.test_requests import Company

PAGE = "/api/temporal/namespaces/default/workflows/job-1"


@pytest.fixture
def temporal():
    got = []

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            got.append((self.path, dict(self.headers)))
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Set-Cookie", "_csrf=1")
            self.end_headers()
            self.wfile.write(b"a timer")

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", got
    server.shutdown()
    server.server_close()


def test_signed_in_people_can_look_and_do_nothing_else(tmp_path, temporal):
    address, got = temporal
    company = Company(tmp_path)
    eli = company.browser(ELI)
    assert eli.get(PAGE).status_code == 404  # it does not run
    company.container.scheduler.ui = address

    assert company.browser().get(PAGE).status_code == 401
    assert eli.get(PAGE, headers=TUNNEL).status_code == 403
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert eli.request(method, PAGE, json={}).status_code == 405
    assert got == []

    page = eli.get(f"{PAGE}?query=a%3D%22b%22")
    assert (page.status_code, page.text) == (200, "a timer")
    assert "set-cookie" not in page.headers
    assert "default-src 'self'" in page.headers["content-security-policy"]
    ((path, headers),) = got
    assert path == f"{PAGE}?query=a%3D%22b%22"
    assert "tl_session" not in str(headers)  # the sign-in stays with us
