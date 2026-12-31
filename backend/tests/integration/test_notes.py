"""Notes about chats in a real database. Server: see test_persistence.py."""

import asyncio
import uuid
from datetime import timedelta

from assistant.domain.entities.answer import Message
from assistant.domain.entities.conversation import SavedMessage
from assistant.domain.entities.note import Note
from assistant.infrastructure.persistence.conversations import PostgresConversations
from assistant.infrastructure.persistence.notes import (
    MAX_TRIES,
    PostgresNotes,
    PostgresQuietChats,
)
from tests.integration.test_persistence import ID, KEYS, needs_server, with_database

A, B = ID["asha"], ID["ravi"]
HOUR = timedelta(hours=1)


async def embed(text):
    return [1.0 if word in text.lower() else 0.01 for word in ("invoice", "crash")] + [0.01] * 510


def stores(database, user=A, limit=1000, embed=embed):
    notes = PostgresNotes(database, user, embed, KEYS.of(user), limit)
    chats = PostgresConversations(database, user, KEYS.of(user), deleted=notes.forget)
    return notes, chats


async def say(chats, chat, *texts):
    await chats.append(chat, [SavedMessage("user", t) for t in texts])


async def later(database, **ages):
    async with database.system_connection() as db:
        for table, age in ages.items():
            await db.execute(f"update {table} set updated_at = now() - $1::interval", age)


@needs_server
def test_only_what_is_new_is_noted_and_a_matter_keeps_its_note():
    async def test(database):
        notes, chats = stores(database)
        chat = str(uuid.uuid4())
        assert await chats.said(chat) == [] and await notes.claim(chat) is None
        await say(chats, chat, "one", "two")
        assert await chats.said(chat) == [Message("user", "one"), Message("user", "two")]
        new = await notes.claim(chat)
        assert [m.content for m in new.messages] == ["one", "two"]
        assert await notes.claim(chat) is None  # somebody is at it

        await say(chats, chat, "three")  # while the notes are being written
        assert await notes.save(chat, [Note("Invoice", "Open.")], new.up_to) is True
        (kept,) = await notes.all()
        assert (kept.title, kept.text, kept.user_id, kept.conversation_id) == (
            "Invoice", "Open.", A, chat,
        )  # fmt: skip
        new = await notes.claim(chat)
        assert [m.content for m in new.messages] == ["three"]
        assert await notes.save(chat, [Note("Invoice", "Paid.", kept.id)], new.up_to) is False
        assert [(n.id, n.text) for n in await notes.all()] == [(kept.id, "Paid.")]
        assert await notes.claim(chat) is None

    with_database(test)


@needs_server
def test_quiet_chats_are_found_once_and_not_tried_for_ever():
    async def test(database):
        (notes, chats), quiet = stores(database), PostgresQuietChats(database)
        old, fresh = str(uuid.uuid4()), str(uuid.uuid4())
        await say(chats, old, "Hi")
        await later(database, conversations=2 * HOUR)
        await say(chats, fresh, "Hi")
        assert await quiet.quiet(HOUR) == [(A, old)]
        assert await notes.waiting(fresh) == [old]
        for _ in range(MAX_TRIES):
            assert await notes.claim(old)
            assert await quiet.quiet(HOUR) == []
            async with database.system_connection() as db:  # it failed, and time went by
                await db.execute("update conversations set note_after = now() - interval '1 min'")
        assert await notes.claim(old) is None and await quiet.quiet(HOUR) == []
        await say(chats, old, "Something new")
        assert await notes.claim(old)

    with_database(test)


@needs_server
def test_a_note_outlives_an_old_chat_but_not_one_the_user_deletes():
    async def test(database):
        notes, chats = stores(database)
        aged, deleted = str(uuid.uuid4()), str(uuid.uuid4())
        for chat in (aged, deleted):
            await say(chats, chat, "Hi")
            await notes.save(chat, [Note(chat, "x")], 0)
        assert len(await notes.all()) == 2
        await chats.delete(deleted)
        assert [n.title for n in await notes.all()] == [aged]
        await later(database, conversations=timedelta(days=31))
        assert await chats.all() == []  # too old
        notes.forget()
        assert [(n.title, n.conversation_id) for n in await notes.all()] == [(aged, "")]
        assert await notes.save(deleted, [Note("back", "x")], 0) is False  # stays deleted
        await later(database, chat_notes=timedelta(days=181))
        notes.forget()
        assert await notes.all() == []

    with_database(test)


@needs_server
def test_the_closest_are_found_also_without_numbers_for_some():
    async def test(database):
        notes, chats = stores(database)
        chat = str(uuid.uuid4())
        await say(chats, chat, "Hi")
        await notes.save(chat, [Note("Crash", "Android."), Note("Invoice", "Open.")], 0)

        async def none(_):
            return None

        free, _ = stores(database, embed=none)
        await free.save(chat, [Note("Free", "Without numbers.")], 0)
        assert await free.closest("invoice") == []
        found = await notes.closest("the invoice")
        titles = {n.id: n.title for n in await free.all()}
        assert [titles[i] for i in found] == ["Invoice", "Crash"] and len(titles) == 3

    with_database(test)


@needs_server
def test_a_long_chat_is_noted_in_parts_and_never_somebody_elses():
    async def test(database):
        notes, chats = stores(database, limit=10)  # 40 characters
        chat = str(uuid.uuid4())
        await say(chats, chat, "x" * 30, "y" * 30, "z")
        first = await notes.claim(chat)
        assert len(first.messages) == 1 and await notes.save(chat, [], first.up_to) is True
        assert len((await notes.claim(chat)).messages) == 2
        theirs, others = stores(database, B)
        assert await theirs.claim(chat) is None and await others.said(chat) == []
        assert await theirs.save(chat, [Note("T", "x")], 0) is False
        assert await theirs.all() == []

    with_database(test)


@needs_server
def test_a_message_added_while_notes_are_saved_is_not_lost():
    async def test(database):
        notes, chats = stores(database)
        chat = str(uuid.uuid4())
        await say(chats, chat, "0")
        for i in range(10):
            up_to = (await notes.claim(chat)).up_to
            await asyncio.gather(notes.save(chat, [], up_to), say(chats, chat, str(i)))
            assert (await notes.claim(chat)) is not None
            async with database.system_connection() as db:
                await db.execute("update conversations set note_after = null, note_tries = 0")

    with_database(test)
