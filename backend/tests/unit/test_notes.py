"""When notes about a chat are written, and which are found. The database: integration tests."""

import asyncio
from datetime import timedelta

import pytest

from assistant.application.ports.notes import Unnoted
from assistant.application.use_cases.keep_notes import KeepNotes
from assistant.config import Settings
from assistant.domain.entities.answer import Message
from assistant.domain.entities.note import Note
from assistant.domain.errors import DomainError
from assistant.domain.policies.notes import MAX_TEXT, OFFERED, offered
from assistant.infrastructure.agent import take_notes
from assistant.infrastructure.agent.take_notes import Taken, TakeNotes
from assistant.infrastructure.scheduler.quiet_chats import NoteQuietChats
from tests.unit.test_agent_graph import FakeSupervisor

SAID = [Message("user", "Is the hosting invoice paid?"), Message("assistant", "Not yet.")]


def note(number, title="Other matter", text="Nothing.", chat="old"):
    return Note(title, text, f"n{number}", "me", chat)


class Store:
    configured = True

    def __init__(self, notes=(), rounds=1, closest=()):
        self.notes, self.rounds, self.by_meaning = list(notes), rounds, closest
        self.claimed, self.saved, self.compared = [], [], 0

    async def all(self):
        return self.notes

    async def closest(self, text):
        self.compared += 1
        if isinstance(self.by_meaning, Exception):
            raise self.by_meaning
        return self.by_meaning

    async def waiting(self, but):
        return ["quiet one"]

    async def claim(self, conversation_id):
        self.claimed.append(conversation_id)
        return Unnoted(SAID, 7) if len(self.claimed) <= self.rounds else None

    async def save(self, conversation_id, notes, up_to):
        self.saved.append((conversation_id, notes, up_to))
        return len(self.saved) < self.rounds


async def written(known, said):
    return [Note("Hosting invoice", "Open.")]


def after(store, *said, began=False, write=written, limit=100):
    async def run():
        keep = KeepNotes(store, write, limit)
        keep.after_answer("this", said, began)
        await asyncio.gather(*keep._tasks)

    asyncio.run(run())
    return store.claimed


def test_a_chat_gets_notes_before_its_beginning_no_longer_goes_along():
    assert after(Store(), "x" * 190) == []
    assert after(Store(), "x" * 210) == ["this"]


def test_a_new_chat_is_the_occasion_for_the_one_before():
    assert after(Store(), "Hi", began=True) == ["quiet one"]


def test_what_is_left_over_gets_a_round_of_its_own():
    store = Store(rounds=3)
    after(store, "x" * 300)
    assert len(store.saved) == 3


def test_a_failure_stays_in_the_background():
    async def broken(known, said):
        raise TimeoutError

    store = Store()
    after(store, "x" * 300, write=broken)
    assert store.saved == []


def test_notes_of_this_chat_always_come_and_of_others_only_a_few():
    others = [note(i) for i in range(30)] + [note(99, "Hosting invoice INV-7")]
    here = [note(200, chat="this")]
    store = Store([*others, *here], closest=["n20"])
    keep = KeepNotes(store, written, 100)
    got = asyncio.run(keep.for_question("what about the hosting thing", "this"))
    assert got[0] == here[0] and len(got) == 1 + OFFERED
    assert {"n99", "n20", "n0"} < {n.id for n in got}  # by words, by meaning, the newest


@pytest.mark.parametrize("closest", [[], DomainError("no credits")])
def test_without_a_search_by_meaning_words_still_find_it(closest):
    notes = [note(i, text="The ERP was checked.") for i in range(30)]
    notes += [note(99, "Falcon crash reports", "Checked in the ERP.")]
    keep = KeepNotes(Store(notes, closest=closest), written, 100)
    got = asyncio.run(keep.for_question("what was it with Falcon in the ERP?", "this"))
    assert got[0].id == "n99"


def test_few_notes_need_no_comparison():
    store = Store([note(i) for i in range(OFFERED)])
    assert len(asyncio.run(KeepNotes(store, written, 100).for_question("x", "this"))) == OFFERED
    assert store.compared == 0
    assert offered([], "x") == []


def test_a_matter_that_comes_up_again_keeps_its_one_note(monkeypatch):
    taken = Taken(notes=[
        {"number": "[1]", "title": "Hosting invoice", "text": "Paid now."},
        {"number": "9", "title": "New", "text": "y" * 5000},
        {"number": "", "title": " ", "text": "without a title"},
    ])  # fmt: skip
    model = FakeSupervisor(taken)
    model.ainvoke = lambda messages, config, ask=model.ainvoke: ask(messages)
    monkeypatch.setattr(take_notes, "chat_model", lambda _: model)
    made = asyncio.run(TakeNotes(Settings(_env_file=None))([note(5)], SAID))
    assert made == [Note("Hosting invoice", "Paid now.", "n5"), Note("New", "y" * MAX_TEXT)]


def test_quiet_chats_are_taken_one_by_one_and_only_for_who_may_use_the_app():
    done = []

    class Notes:
        def __init__(self, user):
            self.user = user

        async def write(self, chat):
            done.append((self.user, chat))
            if chat == "bad":
                raise TimeoutError

    class Quiet:
        configured = True

        async def quiet(self, after):
            assert after == timedelta(hours=1)
            return [("a", "bad"), ("left", "x"), ("b", "good")]

    async def notes_of(user):
        return None if user == "left" else Notes(user)

    asyncio.run(NoteQuietChats(Quiet(), notes_of, timedelta(hours=1)).round())
    assert done == [("a", "bad"), ("b", "good")]
