"""How the floating assistant gets signed in."""

import pytest
from fastapi.testclient import TestClient

from assistant.infrastructure.security.desktop_links import WITHIN, DesktopLinks, challenge_of
from tests.unit.test_login import make, sign_in

SECRET = "s" * 43
OTHER = "o" * 43


def program(client):
    """The assistant's own window: the same computer, but not the browser's cookies."""
    return TestClient(client.app, base_url="http://localhost", client=("127.0.0.1", 5000))


def allow(client, **more):
    return client.post("/api/auth/desktop/allow", json={"challenge": challenge_of(SECRET)}, **more)


def claim(client, code, secret=SECRET, **more):
    body = {"code": code, "secret": secret}
    return client.post("/api/auth/desktop/claim", json=body, **more)


def test_allowing_signs_in_the_same_person_once(tmp_path):
    container, client = make(tmp_path)
    sign_in(container, client, "tl@example.com")
    robot = program(client)
    assert robot.get("/api/auth/me").json()["step"] == "sign_in"

    code = allow(client).json()["code"]

    assert claim(robot, code).status_code == 204
    assert robot.get("/api/auth/me").json()["email"] == "tl@example.com"
    assert claim(program(client), code).status_code == 403


def test_another_program_cannot_use_the_permission(tmp_path):
    container, client = make(tmp_path)
    sign_in(container, client, "tl@example.com")
    code = allow(client).json()["code"]
    robot = program(client)
    assert claim(robot, code, OTHER).status_code == 403
    assert claim(robot, code).status_code == 403  # a wrong try uses it up
    assert robot.get("/api/auth/me").json()["step"] == "sign_in"


def test_only_a_signed_in_person_can_allow(tmp_path):
    _, client = make(tmp_path)
    assert allow(client).status_code == 401
    _, client = make(tmp_path, onboarding_enabled=False)
    assert allow(client).status_code == 404


@pytest.mark.parametrize(
    "headers", [{"origin": "https://evil.example"}, {"x-forwarded-for": "203.0.113.9"}]
)
def test_other_websites_and_tunnels_are_refused(tmp_path, headers):
    container, client = make(tmp_path)
    sign_in(container, client, "tl@example.com")
    assert allow(client, headers=headers).status_code == 403
    code = allow(client).json()["code"]
    assert claim(program(client), code, headers=headers).status_code == 403


def test_a_permission_does_not_last():
    now = [0.0]
    links = DesktopLinks(clock=lambda: now[0])
    code = links.allow("someone", challenge_of(SECRET))
    now[0] = WITHIN
    assert links.claim(code, SECRET) is None


def test_two_people_do_not_mix():
    links = DesktopLinks()
    first = links.allow("first", challenge_of(SECRET))
    second = links.allow("second", challenge_of(OTHER))
    assert links.claim(second, OTHER) == "second"
    assert links.claim(first, SECRET) == "first"


def test_the_installer_is_for_signed_in_people(tmp_path):
    file = tmp_path / "Work-Agent-Setup.exe"
    container, client = make(tmp_path, installer=file)
    path = "/api/auth/desktop/installer"
    assert client.get(path).status_code == 401
    sign_in(container, client, "tl@example.com")
    assert client.get("/api/auth/me").json()["desktop_app"] is False
    assert client.get(path).status_code == 404

    file.write_bytes(b"MZ")
    assert client.get("/api/auth/me").json()["desktop_app"] is True
    found = client.get(path)
    assert found.content == b"MZ"
    assert "Work-Agent-Setup.exe" in found.headers["content-disposition"]
