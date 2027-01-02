"""What is written while an answer is being made waits for its turn, and nothing is asked twice."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from assistant.application.use_cases.ask_agent import STOPPED, AskAgent
from assistant.application.use_cases.queue_questions import GONE, MOST, Asker, QueueQuestions
from assistant.application.use_cases.run_answers import RunAnswers
from assistant.domain.entities.answer import Answer, Message, TextDelta
from assistant.domain.entities.run import Queued, Run
from assistant.domain.errors import DomainError
from tests.unit.test_app import CHAT, TUNNEL, FakeAgent, FakeConversations, client
from tests.unit.test_runs import OTHER, Live, Store, settle


class LiveToo(Live):
    def __init__(self):
        super().__init__()
        self.topics = []

    def changed(self, user_id, topic):
        self.topics.append((user_id, topic))


class Queue:
    """Like the database, but in memory: taking one moves it to the questions being answered."""

    configured = True

    def __init__(self, runs):
        self.rows = []
        self.runs = runs
        self.broken = False

    async def waiting(self, chat):
        await asyncio.sleep(0)
        if self.broken:
            raise DomainError("No database.")
        return [q for q in self.rows if q.conversation_id == chat]

    async def add(self, queued):
        if queued.id not in [q.id for q in self.rows]:
            self.rows.append(queued)

    async def reword(self, queued):
        found = [q.id for q in self.rows]
        if queued.id not in found:
            return False
        self.rows[found.index(queued.id)] = queued
        return True

    async def remove(self, chat, queued_id):
        before = len(self.rows)
        self.rows = [q for q in self.rows if q.id != queued_id]
        return len(self.rows) < before

    async def put_first(self, chat, queued_id):
        found = [q for q in self.rows if q.id == queued_id]
        self.rows = found + [q for q in self.rows if q.id != queued_id]
        return bool(found)

    async def take(self, chat, queued_id):
        await asyncio.sleep(0)
        (queued,) = [q for q in self.rows if q.id == queued_id]
        self.rows.remove(queued)
        await self.runs.add(Run(queued.id, chat, queued.question, datetime.now(UTC)))
        return True


class App:
    """One user with one chat or more. Each question is answered when the test says so."""

    def __init__(self, runs=None, queue=None):
        self.live = LiveToo()
        self.answers = RunAnswers(self.live)
        self.allowed = True
        self.questions = QueueQuestions(self.answers, self.live, self.may)
        self.runs = runs or Store()
        self.queue = queue or Queue(self.runs)
        self.asked = []  # (question, what was stopped for it, mentions)
        self.going = {}
        self.asker = Asker("a", self.runs, self.queue, self.answer)

    async def may(self, user_id):
        return self.allowed

    def answer(self, queued, stopped=""):
        return self._write(queued.question, stopped, queued.mentions)

    async def _write(self, question, stopped, mentions):
        self.asked.append((question, stopped, mentions))
        self.going[question] = asyncio.get_running_loop().create_future()
        yield TextDelta("Well")
        yield await self.going[question]

    async def ask(self, text, chat=CHAT, mentions=()):
        run = Run(text, chat, text, datetime.now(UTC))
        queued = await self.questions.ask(
            self.asker, run, mentions, lambda: self.answer(Queued(text, chat, text))
        )
        await settle()
        return queued

    async def finish(self, question, **how):
        self.going[question].set_result(Answer("Yes", **how))
        await settle()

    async def fail(self, question):
        self.going[question].set_exception(DomainError("No."))
        await settle()

    async def waiting(self, chat=CHAT):
        found, why = await self.questions.waiting(self.asker, chat)
        return [q.question for q in found], why

    @property
    def order(self):
        return [question for question, *_ in self.asked]


def run_test(test):
    async def whole():
        app = App()
        await test(app)
        await app.answers.close()

    asyncio.run(whole())


def test_they_are_asked_one_after_the_other_in_their_order():
    async def test(app):
        assert not await app.ask("one")
        assert await app.ask("two", mentions=("p1",)) and await app.ask("three")
        assert await app.waiting() == (["two", "three"], "") and app.order == ["one"]
        await app.finish("one")
        assert app.order == ["one", "two"] and await app.waiting() == (["three"], "")
        assert app.asked[1] == ("two", "", ("p1",))
        await app.finish("two")
        await app.finish("three")
        assert app.order == ["one", "two", "three"] and await app.waiting() == ([], "")
        assert app.runs.kept == {}
        assert not await app.ask("four")  # the chat is free again

    run_test(test)


def test_other_chats_are_not_held_up():
    async def test(app):
        await app.ask("one")
        assert not await app.ask("elsewhere", OTHER)
        await app.ask("two")
        await app.finish("elsewhere")
        assert app.order == ["one", "elsewhere"] and await app.waiting() == (["two"], "")

    run_test(test)


def test_one_that_comes_twice_is_asked_once():
    async def test(app):
        await app.ask("one")
        assert await app.ask("two") and await app.ask("two")
        assert await app.waiting() == (["two"], "")
        await app.finish("one")
        assert not await app.ask("two")  # it is being answered
        assert app.order == ["one", "two"] and await app.waiting() == ([], "")

    run_test(test)


def test_two_windows_that_send_in_the_same_moment():
    async def test(app):
        queued = await asyncio.gather(*(app.ask(f"q{i}") for i in range(4)))
        assert sorted(queued) == [False, True, True, True] and len(app.asked) == 1

    run_test(test)


def test_a_message_sent_just_as_an_answer_ends_does_not_get_lost():
    async def test(app):
        await app.ask("one")
        await app.ask("two")
        app.going["one"].set_result(Answer("Yes"))
        for steps in range(12):  # at every moment on the way from one to the next
            for _ in range(steps % 3):
                await asyncio.sleep(0)
            await app.questions.ask(
                app.asker, Run(f"n{steps}", CHAT, f"n{steps}", datetime.now(UTC)), (),
                lambda: app.answer(Queued("x", CHAT, "x")),
            ) if steps < MOST - 1 else None  # fmt: skip
        await settle()
        for _ in range(20):
            if open_ones := [q for q, done in app.going.items() if not done.done()]:
                assert len(open_ones) == 1  # never two at once in a chat
                await app.finish(open_ones[0])
        assert len(app.asked) == 2 + MOST - 1 and await app.waiting() == ([], "")

    run_test(test)


def test_send_now_stops_the_present_answer_and_passes_it_on():
    async def test(app):
        for text in ("one", "two", "three", "four"):
            await app.ask(text)
        await app.questions.now(app.asker, CHAT, "three")
        await settle()
        assert app.asked[-1] == ("three", "one", ())
        assert await app.waiting() == (["two", "four"], "")
        status = {run.id: run.status for run in app.answers.now("a")}
        assert status == {"one": "stopped", "three": "running"}
        await app.finish("three")
        assert app.asked[-1] == ("two", "", ())  # only that one leans on what was stopped

    run_test(test)


def test_send_now_in_the_moment_the_answer_is_done():
    async def test(app):
        for text in ("one", "two", "three"):
            await app.ask(text)
        app.going["one"].set_result(Answer("Yes"))
        await app.questions.now(app.asker, CHAT, "three")
        await settle()
        assert app.order[:2] == ["one", "three"] and await app.waiting() == (["two"], "")

    run_test(test)


@pytest.mark.parametrize("why", ["stopped", "failed", "question"])
def test_it_waits_for_the_user_when_something_came_in_between(why):
    async def test(app):
        await app.ask("one")
        await app.ask("two")
        if why == "stopped":
            app.answers.stop("a", "one")
            await settle()
        elif why == "failed":
            await app.fail("one")
        else:
            await app.finish("one", asks=True)
        assert app.order == ["one"] and await app.waiting() == (["two"], why)
        assert ("a", "queue") in app.live.topics
        assert not await app.ask("reply")  # the user's answer comes first, and then it goes on
        await app.finish("reply")
        assert app.order == ["one", "reply", "two"] and await app.waiting() == ([], "")

    run_test(test)


def test_continue_goes_on_and_does_nothing_twice():
    async def test(app):
        await app.ask("one")
        await app.ask("two")
        await app.ask("three")
        await app.fail("one")
        await asyncio.gather(*(app.questions.go_on(app.asker, CHAT) for _ in range(3)))
        await settle()
        assert app.order == ["one", "two"] and await app.waiting() == (["three"], "")

    run_test(test)


def test_one_being_edited_is_not_asked_before_it_is_saved():
    async def test(app):
        for text in ("one", "two", "three"):
            await app.ask(text)
        await app.questions.edit(app.asker, CHAT, "two")
        await app.finish("one")
        assert app.order == ["one"] and await app.waiting() == (["two", "three"], "editing")
        new = Queued("two", CHAT, "two, but better", ("p2",))
        await app.questions.edited(app.asker, CHAT, "two", new)
        await settle()
        assert app.asked[-1] == ("two, but better", "", ("p2",))
        with pytest.raises(DomainError, match=GONE):
            await app.questions.edit(app.asker, CHAT, "two")
        with pytest.raises(DomainError, match=GONE):
            await app.questions.edited(app.asker, CHAT, "two", new)

    run_test(test)


@pytest.mark.parametrize("how", ["leave", "remove", "page closed"])
def test_it_goes_on_after_an_edit_that_came_to_nothing(how):
    async def test(app):
        for text in ("one", "two", "three"):
            await app.ask(text)
        await app.questions.edit(app.asker, CHAT, "two")
        await app.finish("one")
        if how == "leave":
            await app.questions.edited(app.asker, CHAT, "two", None)
        elif how == "remove":
            await app.questions.remove(app.asker, CHAT, "two")
        else:
            await app.questions.go_on(app.asker, CHAT)
        await settle()
        assert app.order == ["one", "three" if how == "remove" else "two"]

    run_test(test)


def test_one_that_is_deleted_is_never_asked():
    async def test(app):
        for text in ("one", "two", "three"):
            await app.ask(text)
        await app.questions.remove(app.asker, CHAT, "two")
        for use in (app.questions.remove, app.questions.now):
            with pytest.raises(DomainError, match=GONE):
                await use(app.asker, CHAT, "two")
        await app.finish("one")
        assert app.order == ["one", "three"]

    run_test(test)


def test_there_is_a_limit():
    async def test(app):
        await app.ask("one")
        for i in range(MOST):
            await app.ask(f"q{i}")
        with pytest.raises(DomainError, match="You can queue up to"):
            await app.ask("too many")
        assert await app.ask("q0")  # it is there already

    run_test(test)


def test_after_a_restart_nothing_begins_by_itself():
    async def test():
        before = App()
        await before.ask("one")
        await before.ask("two")
        await before.answers.close()
        assert list(before.runs.kept) == ["one"]

        app = App(before.runs, before.queue)
        await settle()
        assert app.asked == [] and await app.waiting() == (["two"], "restart")
        await app.questions.go_on(app.asker, CHAT)
        await settle()
        assert app.order == ["two"]
        await app.answers.close()

    asyncio.run(test())


def test_it_stands_still_if_it_cannot_go_on():
    async def test(app):
        await app.ask("one")
        await app.ask("two")
        app.allowed = False  # they left the company meanwhile
        await app.finish("one")
        assert app.order == ["one"] and await app.waiting() == (["two"], "failed")
        app.allowed = True
        for i in range(3):
            await app.ask(f"elsewhere {i}", f"chat {i}")
        with pytest.raises(DomainError, match="You can have up to"):
            await app.questions.go_on(app.asker, CHAT)
        assert await app.waiting() == (["two"], "busy")
        await app.finish("elsewhere 0")
        app.queue.broken = True
        with pytest.raises(DomainError):
            await app.questions.go_on(app.asker, CHAT)
        app.queue.broken = False
        await app.questions.go_on(app.asker, CHAT)
        await settle()
        assert app.order[-1] == "two"

    run_test(test)


def test_an_answer_in_a_deleted_chat_is_stopped():
    async def test(app):
        await app.ask("one")
        await app.questions.chat_deleted("b", CHAT)
        await settle()
        assert app.answers.now("a")[0].status == "running"
        await app.questions.chat_deleted("a", CHAT)
        await settle()
        assert app.answers.now("a")[0].status == "stopped"

    run_test(test)


def test_what_was_stopped_goes_along_but_is_not_saved():
    class Agent(FakeAgent):
        async def stream(self, question, history, *others):
            self.history = history
            yield Answer("Done")

    async def test():
        agent, chats = Agent(), FakeConversations()
        ask = AskAgent(agent, chats)
        async for _ in ask.stream("only this week", [], CHAT, stopped="my tasks"):
            pass
        assert agent.history == [Message("user", "my tasks"), Message("assistant", STOPPED)]
        assert chats.saved == [(CHAT, ["only this week", "Done"])]

    asyncio.run(test())


def test_the_routes_are_for_the_user_alone(tmp_path):
    api = client(tmp_path, FakeAgent(), conversations=FakeConversations())
    path = f"/api/queue/{CHAT}"
    nothing = {"configured": False, "items": [], "paused": ""}
    assert api.get(path).json() == nothing  # without a database nothing can wait
    for method, where in (
        ("get", ""), ("post", "/continue"), ("post", f"/{OTHER}/now"), ("post", f"/{OTHER}/edit"),
        ("delete", f"/{OTHER}/edit"), ("put", f"/{OTHER}"), ("delete", f"/{OTHER}"),
    ):  # fmt: skip
        assert api.request(method, path + where, headers=TUNNEL).status_code == 403


def test_the_routes_queue_change_and_ask(tmp_path):
    asked = []

    class Agent(FakeAgent):
        async def stream(self, question, history, *others):
            asked.append((question, others[:4]))
            while not go_on:
                await asyncio.sleep(0.01)
            yield Answer("Done")

    go_on, runs = [], Store()
    api = client(tmp_path, Agent(), conversations=FakeConversations())
    container = api.app.state.container
    container.runs, container.queue = runs, Queue(runs)
    ids = [CHAT.replace("6f1c", f"{n}f1c") for n in range(1, 5)]
    path = f"/api/queue/{CHAT}"
    with api:
        for run_id, question in zip(ids, ("a", "b", "c", "d"), strict=True):
            body = {"id": run_id, "question": question, "conversation_id": CHAT}
            sent = api.post("/api/runs", json=body)
            assert sent.json() == {"queued": question != "a"}, sent.text
        assert api.put(f"{path}/{ids[1]}", json={"question": "  "}).status_code == 422
        assert api.put(f"{path}/{ids[1]}", json={"question": " B "}).status_code == 204
        assert api.delete(f"{path}/{ids[2]}").status_code == 204
        gone = api.post(f"{path}/{ids[2]}/now")
        assert (gone.status_code, gone.json()["detail"]) == (400, GONE)
        seen = api.get(path).json()
        assert [q["question"] for q in seen["items"]] == ["B", "d"] and seen["paused"] == ""
        go_on.append(True)
        for _ in range(100):
            if len(asked) == 3:
                break
            api.get("/api/health")
    assert [q for q, _ in asked] == ["a", "B", "d"]
    assert len({rights for _, rights in asked}) <= 2  # those of a question sent directly


def test_an_answer_says_to_the_page_why_not_that_it_asks():
    from assistant.interfaces.http.routes.ask import as_dict

    assert "asks" not in as_dict(replace(Answer("Which one?"), asks=True))
