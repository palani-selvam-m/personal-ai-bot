"""How much of a chat goes along with a question. It goes by the amount of text, not by messages:
a model can only read so much, and every word costs. What no longer fits is in the chat's notes."""

from collections.abc import Sequence

from assistant.domain.entities.answer import Message

TOKEN = 4  # characters, roughly
LEAST = 2  # messages that always go along, however long they are


def tokens(texts: Sequence[str]) -> int:
    return sum(map(len, texts)) // TOKEN


def _fitting(texts: Sequence[str], limit: int) -> int:
    """How many of them fit, counted from the last."""
    count = length = 0
    for text in reversed(texts):
        length += len(text)
        if length > limit * TOKEN and count >= LEAST:
            break
        count += 1
    return count


def within(history: Sequence[Message], limit: int) -> list[Message]:
    """The latest messages, oldest first, up to this many tokens."""
    count = _fitting([m.content for m in history], limit)
    return list(history)[len(history) - count :]


def nearby(
    messages: Sequence[dict[str, str]], leans_on: Sequence[int], limit: int
) -> list[dict[str, str]]:
    """The last message with the ones just before it, and those it leans on with their replies.

    For those who look something up: the rest would only distract, and costs again at every step.
    `leans_on` counts the user's messages before the last one, newest first, from 1.
    """
    before = messages[:-1]
    asked = [i for i, m in enumerate(before) if m["role"] == "user"][::-1]
    count = _fitting([m["content"] for m in before], limit)
    keep = set(range(len(before) - count, len(messages)))
    for number in leans_on:
        if 0 < number <= len(asked):
            keep |= {asked[number - 1], asked[number - 1] + 1}
    return [m for i, m in enumerate(messages) if i in keep]
