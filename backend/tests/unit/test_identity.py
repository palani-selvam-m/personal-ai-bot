"""Google or Microsoft opens an identity, and the ERP says whose it is. All are stand-ins."""

import asyncio
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.entities.identity import Employee, Login
from assistant.infrastructure.org import still_employed as still_employed_module
from assistant.infrastructure.sources.erp_oauth import ErpOAuth
from assistant.interfaces.http.app import create_app

URL = "https://erp.example/mcp"
COM = Login("google", "g-com", "asha@company.com")
ORG = Login("google", "g-org", "asha@company.org")
MAIL = Login("google", "g-mail", "asha.private@gmail.com")
ASHA = Employee("SS1", "asha@company.com", "Asha R", True)
RAVI = Employee("SS2", "ravi@company.com", "Ravi K", True)


class Erp:
    """Whoever is signed in on its page. Each sign-in gets a token of its own."""

    def __init__(self):
        self.signed_in, self.tokens, self.revoked, self.problem = ASHA, {}, [], None

    def install(self, monkeypatch, container):
        erp = self

        def start(oauth, url):
            state = f"state-{len(erp.tokens)}-{id(oauth)}"
            oauth._pending[state] = {"url": url}
            return f"https://erp.example/authorize?state={state}"

        def finish(oauth, state, code):
            oauth._pending.pop(state)
            token = f"token-{len(erp.tokens)}"
            erp.tokens[token] = erp.signed_in
            oauth._store.save("erp_client", {"client_id": "app"})
            oauth._store.save("erp_token", {"url": URL, "access_token": token})

        def sign_out(oauth):
            erp.revoked.append((oauth._store.load("erp_token") or {}).get("access_token"))
            oauth._store.delete("erp_token")

        async def read(mcp):
            if erp.problem:
                raise erp.problem
            return erp.tokens[mcp._oauth._store.load("erp_token")["access_token"]]

        monkeypatch.setattr(ErpOAuth, "start", start)
        monkeypatch.setattr(ErpOAuth, "finish", finish)
        monkeypatch.setattr(ErpOAuth, "sign_out", sign_out)
        container.erp_sign_in._read = container.still_employed._read = read


class World:
    def __init__(self, tmp_path, monkeypatch, vault):
        settings = Settings(
            _env_file=None, data_dir=tmp_path, onboarding_enabled=True, erp_mcp_url=URL,
            google_client_id="id", google_client_secret="secret",
        )  # fmt: skip
        self.container, self.vault = build_container(settings), vault
        self.erp, self.patch = Erp(), monkeypatch
        self.erp.install(monkeypatch, self.container)
        self.app = create_app(self.container)

    def browser(self):
        return TestClient(self.app, base_url="http://localhost", client=("127.0.0.1", 1))

    def google(self, browser, account):
        """Signs in with Google, and returns what the page then shows."""
        self.patch.setattr(self.container.login, "finish", lambda *_: account)
        self._there_and_back(browser, "/api/auth/google/start", "/api/connections/gmail/callback")
        return browser.get("/api/auth/me").json()

    def confirm(self, browser, employee=None):
        """Signs in to the ERP as this employee, and returns what the page is told."""
        self.erp.signed_in = employee
        return self._there_and_back(
            browser, "/api/connections/erp/start", "/api/connections/erp/callback"
        )

    @staticmethod
    def _there_and_back(browser, start, callback):
        there = browser.get(start, follow_redirects=False).headers["location"]
        state = parse_qs(urlsplit(there).query)["state"][0]
        back = browser.get(
            callback, params={"state": state, "code": "c"}, follow_redirects=False
        )
        return parse_qs(urlsplit(back.headers["location"]).query).get("error", [""])[0]

    def signed_in(self, account=COM, employee=ASHA):
        browser = self.browser()
        self.google(browser, account)
        assert self.confirm(browser, employee) == ""
        return browser


@pytest.fixture
def world(tmp_path, monkeypatch, vault):
    return World(tmp_path, monkeypatch, vault)


def test_google_and_then_the_erp_make_an_identity(world):
    browser = world.browser()
    page = world.google(browser, COM)
    assert (page["step"], page["email"], page["employee_id"]) == ("confirm", COM.email, "")
    assert browser.get("/api/memories").status_code == 401  # only the confirm step is open
    assert (world.vault.people, world.vault.values) == ({}, {})

    assert world.confirm(browser, ASHA) == ""
    page = browser.get("/api/auth/me").json()
    assert (page["step"], page["employee_id"], page["name"]) == ("ready", "SS1", "Asha R")
    assert page["logins"] == [COM.email]
    assert browser.get("/api/memories").status_code == 200
    (user_id,) = world.vault.people
    assert {name for who, name in world.vault.values if who == user_id} == {
        "erp_client",
        "erp_token",
    }
    assert world.container.workspace(user_id).erp_oauth.signed_in(URL)


def test_next_time_google_is_enough(world):
    world.signed_in()
    assert world.google(world.browser(), COM)["step"] == "ready"


def test_every_login_that_the_erp_confirms_opens_the_same_identity(world):
    for account in (COM, ORG, MAIL):
        page = world.signed_in(account).get("/api/auth/me").json()
        assert page["employee_id"] == "SS1"
    assert len(world.vault.people) == 1
    assert page["logins"] == [COM.email, ORG.email, MAIL.email]


@pytest.mark.parametrize(
    ("employee", "said"),
    [(None, "no employee record"), (Employee("SS9", "x@company.com", "X", False), "not active")],
)
def test_without_an_active_employee_there_is_no_access_and_nothing_is_kept(world, employee, said):
    browser = world.browser()
    world.google(browser, MAIL)
    assert said in world.confirm(browser, employee)
    assert browser.get("/api/memories").status_code == 401
    assert (world.vault.people, world.vault.accounts) == ({}, {})
    assert not [who for who, _ in world.vault.values if who]  # only the app's own registration
    assert world.erp.revoked == ["token-0"]


def test_connecting_a_colleagues_erp_account_is_refused_and_the_old_one_stays(world):
    browser = world.signed_in()
    (user_id,) = world.vault.people
    before = dict(world.vault.values)
    assert "another employee" in world.confirm(browser, RAVI)
    assert world.vault.values == before
    assert world.erp.revoked == ["token-1"]
    assert browser.get("/api/auth/me").json()["employee_id"] == "SS1"
    assert list(world.vault.people) == [user_id]


def test_a_login_cannot_move_to_another_employee(world):
    world.signed_in()
    world.vault.end(next(iter(world.vault.people)), active=True)
    browser = world.browser()
    assert world.google(browser, COM)["step"] == "confirm"
    assert "another employee" in world.confirm(browser, RAVI)
    assert browser.get("/api/auth/me").json()["step"] == "confirm"


def test_signing_in_as_someone_new_signs_the_other_person_out(world):
    browser = world.signed_in()
    assert world.google(browser, ORG)["step"] == "confirm"
    assert browser.get("/api/memories").status_code == 401
    assert world.confirm(browser, RAVI) == ""  # a colleague at the same computer
    assert browser.get("/api/auth/me").json()["employee_id"] == "SS2"


def test_an_erp_sign_in_cannot_be_finished_in_another_browser(world):
    mine, theirs = world.browser(), world.browser()
    world.google(mine, COM)
    world.google(theirs, MAIL)
    start = mine.get("/api/connections/erp/start", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    theirs.get(
        "/api/connections/erp/callback", params={"state": state, "code": "c"},
        follow_redirects=False,
    )  # fmt: skip
    assert theirs.get("/api/auth/me").json()["step"] == "confirm"
    assert world.vault.people == {}


def test_the_erp_step_needs_a_sign_in_first(world):
    start = world.browser().get("/api/connections/erp/start", follow_redirects=False)
    assert "Sign+in+first" in start.headers["location"]


def test_a_user_from_before_keeps_their_connections(world):
    old = world.vault.join(COM.email, employee_id="", email="")
    world.vault.addresses[COM.email] = old
    world.vault.save(old, "gmail", "sealed")
    browser = world.browser()
    assert world.google(browser, COM)["step"] == "confirm"
    assert world.confirm(browser, ASHA) == ""
    assert list(world.vault.people) == [old]
    assert world.vault.values[old, "gmail"] == "sealed"


# Later on


def later(world, **values):
    (user_id,) = world.vault.people
    world.vault.people[user_id] = still_employed_module.Identity(
        **{**vars(world.vault.people[user_id]), "checked_at": datetime.now(UTC) - timedelta(days=2)}
    )
    return user_id


def test_someone_who_left_loses_access_and_their_jobs_stop(world):
    browser = world.signed_in()
    user_id = later(world)
    world.erp.tokens["token-0"] = Employee("SS1", ASHA.email, ASHA.name, False)
    assert asyncio.run(world.container.jobs_of(user_id)) is None
    assert browser.get("/api/memories").status_code == 401
    assert world.vault.people[user_id].active is False
    assert world.google(browser, COM)["step"] == "confirm"
    assert "not active" in world.confirm(browser, Employee("SS1", ASHA.email, ASHA.name, False))


@pytest.mark.parametrize("refusal", ["signed out", 401])
def test_when_the_erp_sign_in_has_ended_it_is_confirmed_again(world, refusal):
    browser = world.signed_in()
    user_id = later(world)
    if refusal == 401:
        response = httpx.Response(401, request=httpx.Request("GET", URL))
        error = httpx.HTTPStatusError("no", request=response.request, response=response)
        world.erp.problem = ExceptionGroup("mcp", [error])
    else:
        world.vault.delete(user_id, "erp_token")
    assert browser.get("/api/auth/me").json()["step"] == "confirm"
    assert asyncio.run(world.container.jobs_of(user_id)) is None
    world.erp.problem = None
    assert world.confirm(browser, ASHA) == ""
    assert browser.get("/api/auth/me").json()["step"] == "ready"
    assert asyncio.run(world.container.jobs_of(user_id))


def test_while_the_erp_is_away_only_those_it_confirmed_get_in(world):
    browser = world.signed_in()
    later(world)
    world.erp.problem = ConnectionError("away")
    assert browser.get("/api/auth/me").json()["step"] == "ready"
    assert world.google(world.browser(), COM)["step"] == "ready"
    new = world.browser()
    world.google(new, MAIL)
    assert "could not be asked" in world.confirm(new, ASHA)
    assert new.get("/api/auth/me").json()["step"] == "confirm"


def test_cookies_do_not_stand_in_for_each_other(world):
    sessions, browser = world.container.sessions, world.browser()
    user_id = world.vault.join("asha@company.com")
    for name, value in (
        ("tl_session", sessions.create_login(COM)),
        ("tl_login", sessions.create(user_id)),
        ("tl_session", world.container.store.seal(ASHA.email)),  # from before
    ):
        browser.cookies.clear()
        browser.cookies.set(name, value)
        assert browser.get("/api/auth/me").json()["step"] == "sign_in"
