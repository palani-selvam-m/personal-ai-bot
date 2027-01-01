from dataclasses import replace

from tests.unit.test_app import TUNNEL, FakeAgent, client

TRACE = "a" * 32


class Ratings:
    configured = True

    def __init__(self):
        self.calls = []

    async def rate(self, *given):
        self.calls.append(("rate", *given))

    async def allow(self, *given):
        self.calls.append(("allow", *given))

    async def take_back(self, *given):
        self.calls.append(("take back", *given))


def test_ratings_and_the_permission_to_use_an_answer(tmp_path):
    api = client(tmp_path, FakeAgent())
    ratings = Ratings()
    api.app.state.container = replace(api.app.state.container, ratings=ratings)
    rated = {"rating": "down", "tools_used": ["get_list"], "trace": TRACE}
    path = f"/api/feedback/{TRACE}/example"
    assert api.post("/api/feedback", json=rated).status_code == 204
    assert api.put(path, json={"note": "Wrong day"}).status_code == 204
    assert api.delete(path).status_code == 204
    assert ratings.calls == [
        ("rate", TRACE, "down", ["get_list"]), ("allow", TRACE, "Wrong day"), ("take back", TRACE)
    ]  # fmt: skip
    ratings.calls.clear()
    # A visitor's thumb is only counted, and an answer without a record as well.
    assert api.post("/api/feedback", json=rated, headers=TUNNEL).status_code == 204
    assert api.post("/api/feedback", json={**rated, "trace": ""}).status_code == 204
    assert api.put(path, json={}, headers=TUNNEL).status_code == 403
    assert api.delete(path, headers=TUNNEL).status_code == 403
    assert api.post("/api/feedback", json={**rated, "trace": "x"}).status_code == 422
    assert ratings.calls == []
