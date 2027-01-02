"""What users think of their answers. Server: see test_persistence.py."""

import json
import uuid
from datetime import UTC, datetime

import pytest

from assistant.domain.entities.conversation import SavedMessage
from assistant.domain.errors import DomainError
from assistant.domain.policies.health import window
from assistant.infrastructure.persistence.ratings import Examples, PostgresRatings
from assistant.infrastructure.persistence.traces import PostgresTraces
from tests.integration.test_persistence import ID, KEYS, chats_of, needs_server, with_database


def ratings_of(database, name):
    return PostgresRatings(database, ID[name], KEYS.of(ID[name]))


async def answered(database, name="asha"):
    chat, trace = str(uuid.uuid4()), uuid.uuid4().hex
    await chats_of(database, name).append(chat, [
        SavedMessage("user", "Is it late?"), SavedMessage("assistant", "No.", trace=trace),
    ])  # fmt: skip
    return chat, trace


async def shown(database, chat):
    reply = (await chats_of(database, "asha").messages(chat))[1]
    return reply.rating, reply.example


@needs_server
def test_no_text_is_kept_until_the_user_agrees_and_it_goes_when_taken_back():
    async def test(database):
        ratings, examples = ratings_of(database, "asha"), Examples(database, KEYS)
        chat, trace = await answered(database)
        with pytest.raises(DomainError, match="Rate"):
            await ratings.allow(trace)
        await ratings.rate(trace, "down", ["get_list"])
        async with database.system_connection() as db:
            row = await db.fetchrow("select * from ratings")
        assert (row["question"], row["answer"], row["note"]) == ("", "", "")
        assert await examples.all() == [] and await shown(database, chat) == ("down", False)
        await ratings.allow(trace, " It is late. ")
        await ratings.rate(trace, "down", ["get_list"])  # the same click again changes nothing
        (example,) = await examples.all()
        assert (example.rating, example.question, example.answer, example.note, example.tools) == (
            "down", "Is it late?", "No.", "It is late.", ["get_list"],
        )  # fmt: skip
        assert await shown(database, chat) == ("down", True)
        await ratings.take_back(trace)
        assert await examples.all() == [] and await shown(database, chat) == ("down", False)
        async with database.system_connection() as db:
            assert await db.fetchval("select question || answer || note from ratings") == ""

    with_database(test)


@needs_server
def test_nobody_can_rate_away_or_allow_an_answer_of_someone_else():
    async def test(database):
        _, trace = await answered(database)
        await ratings_of(database, "asha").rate(trace, "up", [])
        await ratings_of(database, "ravi").rate(trace, "down", [])  # a row of their own
        with pytest.raises(DomainError):
            await ratings_of(database, "ravi").allow(trace)
        await ratings_of(database, "asha").allow(trace)
        await ratings_of(database, "ravi").take_back(trace)
        assert [e.rating for e in await Examples(database, KEYS).all()] == ["up"]

    with_database(test)


@needs_server
def test_it_goes_with_the_chat_and_monitoring_only_counts():
    async def test(database):
        ratings = ratings_of(database, "asha")
        chat, trace = await answered(database)
        await ratings.rate(trace, "up", [])
        await ratings.allow(trace)
        found = await PostgresTraces(database).metrics(
            window("7d", datetime.now(UTC)), "UTC"
        )
        assert found["ratings"] == {"good": 1, "bad": 0, "examples": 1}
        assert "late" not in json.dumps(found, default=str)
        await chats_of(database, "asha").delete(chat)
        assert await Examples(database, KEYS).all() == []
        async with database.system_connection() as db:
            assert await db.fetchval("select count(*) from ratings") == 0

    with_database(test)
