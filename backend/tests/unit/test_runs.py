"""Answers go on without a page, and are there when it comes back."""

import asyncio
from datetime import UTC, datetime

import pytest

from assistant.application.ports.live import RunPart
from assistant.application.use_cases import run_answers
from assistant.application.use_cases.run_answers import RunAnswers
from assistant.domain.entities.answer import Answer, Progress, TextDelta, TextReset
from assistant.domain.entities.run import Run
from assistant.domain.errors import DomainError
from tests.unit.test_app import CHAT, TUNNEL, FakeAgent, FakeConversations, client
from tests.unit.test_users import browser, make

OTHER = CHAT.replace("6f1c", "7f1c")


class Live:
    def __init__(self):
        self.told = []

    def run(self, user_id, part):
        self.told.append((user_id, part))


class Store:
    configured = True

    def __init__(self, *left, fails=False):
        self.kept = {run.id: run for run in left}
        self.fails = fails

    async def add(self, run):
        if self.fails:
            raise DomainError("No database.")
        self.kept[run.id] = run

    async def remove(self, run_id):
        if self.fails:
            raise DomainError("No database.")
        self.kept.pop(run_id, None)

    async def left(self):
        return list(self.kept.values())


def asked(n=1, chat=CHAT):
    return Run(f"run-{n}", chat, "status?", datetime.now(UTC))


class Slow:
    """Writes a little, and the rest once it may."""

    def __init__(self):
        self.go_on = asyncio.Event()
        self.started = 0
        self.ended = 0

    async def __call__(self):
        self.started += 1
        try:
            yield Progress("Checking Gmail")
            yield TextDelta("wrong")
            yield TextReset()
            yield TextDelta("All ")
            await self.go_on.wait()
            yield TextDelta("good.")
            yield Answer("All good.")
        finally:
            self.ended += 1


async def settle():
    for _ in range(20):
        await asyncio.sleep(0)


def test_an_answer_goes_on_by_itself_and_shows_how_far_it_is():
    async def test():
        live, store, slow = Live(), Store(), Slow()
        runs = RunAnswers(live)
        await runs.start("a", asked(), slow, store)
        await settle()
        (seen,) = runs.now("a")
        assert (seen.status, seen.steps, seen.text) == ("running", ["Checking Gmail"], "All ")
        assert list(store.kept) == ["run-1"]
        assert await runs.cut_off("a", store) == []  # it is being made
        assert runs.now("b") == []
        slow.go_on.set()
        await settle()
        assert seen.text == "All "  # what was given does not change afterwards
        (over,) = runs.now("a")
        assert (over.status, over.text, over.answer) == ("done", "All good.", Answer("All good."))
        assert store.kept == {} and slow.ended == 1
        assert {who for who, _ in live.told} == {"a"}
        parts = [part for _, part in live.told]
        assert (parts[0].status, parts[-1].status) == ("running", "done")
        assert RunPart("run-1", TextDelta("good.")) in parts

    asyncio.run(test())


def test_a_question_that_arrives_twice_is_answered_once():
    async def test():
        runs, slow = RunAnswers(Live()), Slow()
        for _ in range(2):
            await runs.start("a", asked(), slow, Store())
        await settle()
        assert slow.started == 1
        await runs.close()

    asyncio.run(test())


def test_only_so_many_at_once():
    async def test():
        runs, slow = RunAnswers(Live()), Slow()
        await runs.start("a", asked(1), slow, Store())
        with pytest.raises(DomainError, match="in this chat"):
            await runs.start("a", asked(2), slow, Store())
        await runs.start("a", asked(3, OTHER), slow, Store())
        await runs.start("a", asked(4, ""), slow, Store())
        with pytest.raises(DomainError, match="up to 3 answers"):
            await runs.start("a", asked(5, ""), slow, Store())
        await runs.start("b", asked(1), slow, Store())  # somebody else's are their own
        await runs.close()

    asyncio.run(test())


def test_only_its_user_can_stop_it_and_what_was_written_stays():
    async def test():
        runs, slow, store = RunAnswers(Live()), Slow(), Store()
        await runs.start("a", asked(), slow, store)
        await settle()
        runs.stop("b", "run-1")
        await runs.dismiss("a", "run-1", store)  # not a way to lose one being made
        await settle()
        assert runs.now("a")[0].status == "running"
        runs.stop("a", "run-1")
        await settle()
        (run,) = runs.now("a")
        assert (run.status, run.text, slow.ended, store.kept) == ("stopped", "All ", 1, {})
        await runs.start("a", asked(2), slow, store)  # the chat is free again
        await runs.close()

    asyncio.run(test())


def test_what_a_restart_cut_off_is_shown_until_it_is_dismissed():
    async def test():
        runs, store = RunAnswers(Live()), Store()
        await runs.start("a", asked(), Slow(), store)
        await settle()
        await runs.close()
        assert list(store.kept) == ["run-1"]

        after = RunAnswers(Live())
        (run,) = await after.cut_off("a", store)
        assert (run.status, run.question) == ("interrupted", "status?")
        await after.dismiss("a", "run-1", store)
        assert await after.cut_off("a", store) == []

    asyncio.run(test())


def test_failures_are_told(monkeypatch):
    async def refused():
        raise DomainError("No data source is connected yet.")
        yield

    async def broken():
        yield Progress("Reading")
        raise RuntimeError("hunter2")

    async def nothing():
        yield Progress("Reading")

    async def forever():
        await asyncio.sleep(60)
        yield

    async def test():
        for events, problem in (
            (refused, "No data source is connected yet."),
            (broken, "Something went wrong."),
            (nothing, "Something went wrong."),
            (forever, "This took too long and was stopped. Please try again."),
        ):
            runs = RunAnswers(Live())
            monkeypatch.setattr(run_answers, "LONGEST", 0.02 if events is forever else 60)
            await runs.start(
                "a", asked(), events, Store(fails=True), lambda error: "Something went wrong."
            )
            await asyncio.sleep(0.06)
            (run,) = runs.now("a")
            assert (run.status, run.problem) == ("failed", problem)

    asyncio.run(test())


def test_an_ended_one_is_forgotten_after_a_while(monkeypatch):
    monkeypatch.setattr(run_answers, "KEEP", 0.01)

    async def test():
        runs, slow = RunAnswers(Live()), Slow()
        slow.go_on.set()
        await runs.start("a", asked(), slow, Store())
        await asyncio.sleep(0.05)
        assert runs._runs == {} and runs._tasks == {}

    asyncio.run(test())


def test_the_routes_start_an_answer_for_the_user_alone(tmp_path):
    chats = FakeConversations()
    api = client(tmp_path, FakeAgent(), conversations=chats)
    body = {"id": OTHER, "question": " status? ", "conversation_id": CHAT}
    assert api.post("/api/runs", json=body, headers=TUNNEL).status_code == 403
    assert browser(make(tmp_path)).post("/api/runs", json=body).status_code == 401
    with api:  # one event loop for all of it, as in the real app
        assert api.post("/api/runs", json=body).status_code == 202
        assert api.post(f"/api/runs/{OTHER}/stop").status_code == 204  # too late does no harm
        assert api.delete(f"/api/runs/{OTHER}").status_code == 204
        assert api.post("/api/runs", json={"question": "x"}).status_code == 422
    assert chats.saved in ([(CHAT, ["status?", "echo: status?"])], [])
