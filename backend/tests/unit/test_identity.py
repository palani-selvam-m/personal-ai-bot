"""Signing in with the ERP, which says who someone is. The ERP is a stand-in."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from assistant.config import Settings
from assistant.container import build_container
from assistant.domain.entities.identity import Employee
from assistant.infrastructure.org import still_employed as still_employed_module
from assistant.infrastructure.sources.erp_oauth import ErpOAuth
from assistant.interfaces.http.app import create_app

URL = "https://erp.example/mcp"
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
            erp_mcp_allowed_tools="get_list",
        )  # fmt: skip
        self.container, self.vault = build_container(settings), vault
        self.erp, self.patch = Erp(), monkeypatch
        self.erp.install(monkeypatch, self.container)
        self.app = create_app(self.container)

    def browser(self):
        return TestClient(self.app, base_url="http://localhost", client=("127.0.0.1", 1))

    def sign_in(self, browser, employee=ASHA):
        """Goes to the ERP and back as this employee. Returns the error the page is told."""
        self.erp.signed_in = employee
        return self._there_and_back(
            browser, "/api/connections/erp/start", "/api/connections/erp/callback"
        )

    @staticmethod
    def page(browser):
        return browser.get("/api/auth/me").json()

    @staticmethod
    def _there_and_back(browser, start, callback):
        there = browser.get(start, follow_redirects=False).headers["location"]
        state = parse_qs(urlsplit(there).query)["state"][0]
        back = browser.get(
            callback, params={"state": state, "code": "c"}, follow_redirects=False
        )
        return parse_qs(urlsplit(back.headers["location"]).query).get("error", [""])[0]

    def signed_in(self, employee=ASHA):
        browser = self.browser()
        assert self.sign_in(browser, employee) == ""
        return browser


@pytest.fixture
def world(tmp_path, monkeypatch, vault):
    return World(tmp_path, monkeypatch, vault)


def test_the_erp_alone_signs_someone_in_and_is_connected(world):
    browser = world.browser()
    assert world.page(browser)["step"] == "sign_in"
    assert browser.get("/api/memories").status_code == 401

    assert world.sign_in(browser) == ""
    page = world.page(browser)
    assert (page["step"], page["employee_id"], page["name"]) == ("ready", "SS1", "Asha R")
    assert browser.get("/api/memories").status_code == 200
    (user_id,) = world.vault.people
    assert {name for who, name in world.vault.values if who == user_id} == {
        "erp_client",
        "erp_token",
    }
    person = world.container.workspace(user_id)
    assert person.erp_oauth.signed_in(URL)
    assert person.mcp.allowed_names("erp") == {"get_list"}  # nothing left to set up


def test_signing_in_stays_in_the_tab_and_connecting_again_closes_its_own(world):
    browser = world.browser()
    places = []
    for _ in range(2):
        start = browser.get("/api/connections/erp/start", follow_redirects=False)
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        back = browser.get(
            "/api/connections/erp/callback", params={"state": state, "code": "c"},
            follow_redirects=False,
        )  # fmt: skip
        places.append(urlsplit(back.headers["location"]).query)
    assert places == ["", "connected=1"]


def test_signing_in_again_opens_the_same_identity(world):
    for _ in range(3):
        assert world.page(world.signed_in())["employee_id"] == "SS1"
    assert len(world.vault.people) == 1


@pytest.mark.parametrize(
    ("employee", "said"),
    [(None, "no employee record"), (Employee("SS9", "x@company.com", "X", False), "not active")],
)
def test_without_an_active_employee_there_is_no_access_and_nothing_is_kept(world, employee, said):
    browser = world.browser()
    assert said in world.sign_in(browser, employee)
    assert browser.get("/api/memories").status_code == 401
    assert world.vault.people == {}
    assert not [who for who, _ in world.vault.values if who]  # only the app's own registration
    assert world.erp.revoked == ["token-0"]


def test_connecting_a_colleagues_erp_account_is_refused_and_the_old_one_stays(world):
    browser = world.signed_in()
    (user_id,) = world.vault.people
    before = dict(world.vault.values)
    assert "another employee" in world.sign_in(browser, RAVI)
    assert world.vault.values == before
    assert world.erp.revoked == ["token-1"]
    assert world.page(browser)["employee_id"] == "SS1"
    assert list(world.vault.people) == [user_id]


def test_after_signing_out_a_colleague_can_sign_in_at_the_same_computer(world):
    browser = world.signed_in()
    assert browser.post("/api/auth/logout", json={}).status_code == 204
    assert world.page(browser)["step"] == "sign_in"
    assert world.sign_in(browser, RAVI) == ""
    assert world.page(browser)["employee_id"] == "SS2"
    assert len(world.vault.people) == 2


def test_an_erp_sign_in_cannot_be_finished_in_another_browser(world):
    mine, theirs = world.browser(), world.browser()
    theirs.get("/api/connections/erp/start", follow_redirects=False)
    start = mine.get("/api/connections/erp/start", follow_redirects=False)
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    back = theirs.get(
        "/api/connections/erp/callback", params={"state": state, "code": "c"},
        follow_redirects=False,
    )  # fmt: skip
    assert "error=" in back.headers["location"]
    assert world.page(theirs)["step"] == "sign_in"
    assert world.vault.people == {}


def test_a_user_from_before_keeps_their_connections(world):
    old = world.vault.join(ASHA.email, employee_id="", email="")
    world.vault.addresses[ASHA.email] = old
    world.vault.save(old, "gmail", "sealed")
    assert world.sign_in(world.browser(), RAVI) == ""  # not theirs
    assert world.sign_in(world.browser()) == ""
    assert world.vault.people[old].employee_id == "SS1"
    assert len(world.vault.people) == 2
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
    gone = Employee("SS1", ASHA.email, ASHA.name, False)
    world.erp.tokens["token-0"] = gone
    assert asyncio.run(world.container.jobs_of(user_id)) is None
    assert browser.get("/api/memories").status_code == 401
    assert world.vault.people[user_id].active is False
    assert world.page(browser)["step"] == "sign_in"
    assert "not active" in world.sign_in(browser, gone)


def end_erp_sign_in(world, refusal="signed out"):
    user_id = later(world)
    if refusal == 401:
        response = httpx.Response(401, request=httpx.Request("GET", URL))
        error = httpx.HTTPStatusError("no", request=response.request, response=response)
        world.erp.problem = ExceptionGroup("mcp", [error])
    else:
        world.vault.delete(user_id, "erp_token")
    return user_id


@pytest.mark.parametrize("refusal", ["signed out", 401])
def test_when_the_erp_sign_in_has_ended_they_sign_in_again(world, refusal):
    browser = world.signed_in()
    user_id = end_erp_sign_in(world, refusal)
    assert world.page(browser)["step"] == "sign_in"
    assert asyncio.run(world.container.jobs_of(user_id)) is None
    world.erp.problem = None
    assert world.sign_in(browser) == ""
    assert world.page(browser)["step"] == "ready"
    assert asyncio.run(world.container.jobs_of(user_id))


def test_an_ended_session_does_not_keep_a_colleague_out(world):
    browser = world.signed_in()
    end_erp_sign_in(world)
    assert world.sign_in(browser, RAVI) == ""
    assert world.page(browser)["employee_id"] == "SS2"


def test_while_the_erp_is_away_only_those_signed_in_stay(world):
    browser = world.signed_in()
    later(world)
    world.erp.problem = ConnectionError("away")
    assert world.page(browser)["step"] == "ready"
    new = world.browser()
    assert "could not be asked" in world.sign_in(new)
    assert world.page(new)["step"] == "sign_in"


def test_only_a_cookie_that_names_an_identity_opens_it(world):
    seal, browser = world.container.store.seal, world.browser()
    world.vault.join(ASHA.email)
    for value in (
        seal(ASHA.email),  # both are from earlier versions
        seal(json.dumps({"login": ["google", "g-com", ASHA.email]})),
    ):
        browser.cookies.clear()
        browser.cookies.set("tl_session", value)
        assert world.page(browser)["step"] == "sign_in"
