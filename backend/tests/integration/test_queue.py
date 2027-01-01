"""The messages that wait in a chat, in the real database."""

import uuid
from datetime import UTC, datetime

from assistant.domain.entities.conversation import SavedMessage
from assistant.domain.entities.run import Queued, Run
from assistant.infrastructure.persistence.conversations import PostgresConversations
from assistant.infrastructure.persistence.queue import PostgresQueue
from assistant.infrastructure.persistence.runs import PostgresRuns
from tests.integration.test_persistence import ID, KEYS, needs_server, with_database

A, B = ID["asha"], ID["ravi"]


def new():
    return str(uuid.uuid4())


@needs_server
def test_order_changes_and_taking_one():
    async def test(database):
        queue = PostgresQueue(database, A, KEYS.of(A))
        runs = PostgresRuns(database, A, KEYS.of(A))
        chat, other = new(), new()
        one, two, three = (Queued(new(), chat, text, (B,)) for text in ("one", "two", "three"))
        for queued in (one, two, three, one):
            await queue.add(queued)
        await queue.add(Queued(new(), other, "elsewhere"))
        assert await queue.waiting(chat) == [one, two, three]
        assert await queue.put_first(chat, three.id)
        better = Queued(two.id, chat, "two, but better")
        assert await queue.reword(better)
        assert await queue.waiting(chat) == [three, one, better]

        # Somebody else can do nothing with the IDs, nor can the same user in another chat.
        theirs = PostgresQueue(database, B, KEYS.of(B))
        assert await theirs.waiting(chat) == []
        for use in (theirs.take, theirs.remove, theirs.put_first):
            assert not await use(chat, three.id)
        assert not await queue.take(other, three.id)

        await runs.add(Run(new(), chat, "cut off", datetime.now(UTC)))
        elsewhere = Run(new(), other, "cut off elsewhere", datetime.now(UTC))
        await runs.add(elsewhere)
        assert await queue.take(chat, three.id) and not await queue.take(chat, three.id)
        left = {run.id: run.question for run in await runs.left()}
        assert left == {three.id: "three", elsewhere.id: "cut off elsewhere"}
        assert await queue.remove(chat, one.id) and not await queue.remove(chat, one.id)
        assert await queue.waiting(chat) == [better]

    with_database(test)


@needs_server
def test_they_go_with_their_chat():
    async def test(database):
        queue = PostgresQueue(database, A, KEYS.of(A))
        chats = PostgresConversations(database, A, KEYS.of(A))
        chat, other = new(), new()
        await chats.append(chat, [SavedMessage("user", "Hi")])
        for where in (chat, other):
            await queue.add(Queued(new(), where, "next"))
        await chats.delete(chat)
        assert await queue.waiting(chat) == [] and len(await queue.waiting(other)) == 1

    with_database(test)
