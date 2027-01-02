"""The app at a public address, as Cloudflare passes requests on."""

import asyncio
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.entities.answer import Progress
from assistant.infrastructure.security.desktop_links import challenge_of
from assistant.infrastructure.sources.erp_oauth import ErpOAuth
from assistant.interfaces.http.app import create_app
from assistant.interfaces.http.routes import ask

URL = "https://agent.example.com"
HOSTED = {
    "public_url": f"{URL}/",
    "onboarding_enabled": True,
    "admin_emails": "boss@example.com",
    "google_client_id": "id",
    "google_client_secret": "secret",
}
THROUGH = {"x-forwarded-for": "203.0.113.5"}
RULE = {"kind": "rule", "text": "Be short."}


@pytest.fixture
def make(tmp_path):
    pages = tmp_path / "pages"
    (pages / "assets").mkdir(parents=True)
    (pages / "index.html").write_text("<title>the page</title>")
    (pages / "assets" / "a.js").write_text("1")

    def build(url=URL, email="", **values):
        values = {**HOSTED, "pages_dir": pages, **values}
        container = build_container(Settings(_env_file=None, data_dir=tmp_path, **values))
        browser = TestClient(
            create_app(container),
            base_url=url,
            headers=THROUGH,
            client=("127.0.0.1", 5000),
            raise_server_exceptions=False,
        )
        if email:
            user_id = container.vault.join(email)
            browser.cookies.set("tl_session", container.sessions.create(user_id))
        return browser

    return build


@pytest.mark.parametrize(
    ("values", "why"),
    [
        ({"onboarding_enabled": False}, "ONBOARDING_ENABLED"),
        ({"admin_emails": " , "}, "ADMIN_EMAILS"),
        ({"public_url": "http://agent.example.com"}, "https"),
        ({"public_url": f"{URL}/app"}, "https"),
        ({"pages_dir": "missing"}, "npm run build"),
    ],
)
def test_it_is_not_hosted_unsafely(make, values, why):
    with pytest.raises(ValueError, match=why) as error:
        make(**values)
    assert "secret" not in str(error.value)


def test_without_sign_in_there_is_only_the_page(make):
    nobody = make()
    assert nobody.get("/api/auth/me").json()["step"] == "sign_in"
    for path in ("/", "/communication/done", "/team"):
        page = nobody.get(path)
        assert "the page" in page.text
        assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    paths = ("connections", "memories", "conversations", "actions", "jobs", "requests")
    for path in (*paths, "admin/chart"):
        assert nobody.get(f"/api/{path}").status_code == 401
    assert nobody.post("/api/ask", json={"question": "status?"}).status_code == 401
    for path in ("/openapi.json", "/api/nothing", "/assets/missing.js", "/..%2f..%2f.env"):
        assert nobody.get(path).status_code == 404


def test_signed_in_people_can_do_what_they_can_do_locally(make):
    asha = make(email="asha@example.com")
    assert asha.get("/api/connections").json()["editable"] is True
    for path in ("memories", "conversations", "actions", "jobs"):
        assert asha.get(f"/api/{path}").status_code == 200
    # Allowed, and refused only because there is no database here.
    reply = asha.post("/api/memories", json=RULE, headers={"origin": URL})
    assert "DATABASE_URL" in reply.json()["detail"]


def test_only_admins_change_the_chart(make):
    assert make(email="asha@example.com").get("/api/admin/chart").status_code == 403
    assert make(email="boss@example.com").get("/api/admin/chart").status_code != 403


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "https://evil.example"},
        {"origin": "https://other.example.com"},
        {"origin": "null"},
        {"sec-fetch-site": "cross-site"},
        {"host": "evil.example"},
        {"host": "localhost"},
    ],
)
def test_other_websites_and_addresses_are_refused(make, headers):
    asha = make(email="asha@example.com")
    assert asha.post("/api/memories", json=RULE, headers=headers).status_code == 403


def test_the_door_between_assistants_stays_closed(make):
    assert make(email="asha@example.com").post("/a2a/", json={}).status_code == 403


def test_sign_in_returns_to_the_public_address(make, monkeypatch):
    def start(oauth, url):
        return f"{url}?{urlencode({'state': 's', 'redirect_uri': oauth._redirect_uri})}"

    monkeypatch.setattr(ErpOAuth, "start", start)
    browser = make(erp_mcp_url="https://erp.example/mcp")
    start = browser.get("/api/connections/erp/start", follow_redirects=False)
    assert "agent.example.com%2Fapi%2Fconnections%2Ferp%2Fcallback" in start.headers["location"]
    assert "Secure" in start.headers["set-cookie"]


def test_the_page_stays_fresh_and_its_files_are_kept(make):
    browser = make()
    assert browser.get("/chat").headers["cache-control"] == "no-cache"
    assert "immutable" in browser.get("/assets/a.js").headers["cache-control"]


def test_technical_details_stay_in_the_log(make, monkeypatch):
    asha = make(email="asha@example.com")

    def broken(*_):
        raise RuntimeError("password=hunter2")

    monkeypatch.setattr(ask, "as_dict", broken)

    class Agent:
        async def __call__(self, **_):
            return None

    container = asha.app.state.container
    user = container.workspace(container.vault.join("asha@example.com"))
    monkeypatch.setattr(user, "ask_agent", Agent(), raising=False)
    reply = asha.post("/api/ask", json={"question": "status?"})
    assert reply.status_code == 500
    assert "hunter2" not in reply.text


def test_a_silent_answer_gives_a_sign_of_life(monkeypatch):
    monkeypatch.setattr(ask, "PING_EVERY", 0.02)
    ended = []

    async def slow():
        try:
            await asyncio.sleep(0.05)
            yield Progress("Reading")
            await asyncio.sleep(5)
        finally:
            ended.append(True)

    async def run():
        events = slow()
        seen = []
        parts = ask.with_pings(events)
        async for event in parts:
            seen.append(event)
            if event:
                break
        await parts.aclose()
        await events.aclose()
        return seen

    seen = asyncio.run(run())
    assert seen[0] is None and seen[-1] == Progress("Reading")
    assert ended == [True]


def test_the_floating_assistant_signs_in_at_the_public_address(make):
    secret = "s" * 43
    allowed = {"json": {"challenge": challenge_of(secret)}, "headers": {"origin": URL}}
    browser = make(email="tl@example.com")
    code = browser.post("/api/auth/desktop/allow", **allowed).json()["code"]
    robot = TestClient(
        browser.app, base_url=URL, headers={**THROUGH, "origin": URL}, client=("127.0.0.1", 5000)
    )
    claim = {"json": {"code": code, "secret": secret}}

    elsewhere = {"origin": "https://evil.example"}
    assert robot.post("/api/auth/desktop/claim", **claim, headers=elsewhere).status_code == 403
    assert robot.post("/api/auth/desktop/claim", **claim).status_code == 204
    assert robot.get("/api/auth/me").json()["email"] == "tl@example.com"
    assert make().post("/api/auth/desktop/allow", **allowed).status_code == 401
