"""Notes about past chats: how long they are kept, and which of them a message could be about."""

import re
from collections.abc import Iterable, Sequence
from datetime import timedelta

from assistant.domain.entities.note import Note
from assistant.domain.errors import ForeignKnowledge

QUIET = timedelta(hours=1)  # without a new message, until a chat gets its notes
KEEP = timedelta(days=180)  # after the last change; both can be set
MAX_TITLE, MAX_TEXT = 120, 800
OFFERED = 8  # notes from other chats, for one message


def require_own_notes(notes: Iterable[Note], user_id: str) -> None:
    """As `require_own` for memories. It should never find anything."""
    if any(not user_id or note.user_id != user_id for note in notes):
        raise ForeignKnowledge(
            "The answer was stopped, because something that is not yours turned up. "
            "Nothing was sent to the AI. Tell the person who runs this app."
        )


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2}


def by_words(notes: Sequence[Note], text: str) -> list[Note]:
    """Those that share words with the text, the best first. A rare word says more than one that
    is in every note, and a title more than the rest."""
    wanted = _words(text)
    held = [(_words(n.title), _words(n.text)) for n in notes]
    worth = {
        w: 1 / found for w in wanted if (found := sum(w in title | rest for title, rest in held))
    }
    scores = [
        sum(worth.get(w, 0) * (2 if w in title else 1) for w in wanted & (title | rest))
        for title, rest in held
    ]
    ranked = sorted(range(len(notes)), key=lambda i: -scores[i])  # stable: newest first stays
    return [notes[i] for i in ranked if scores[i] > 0]


def offered(notes: Sequence[Note], text: str, closest: Sequence[str] = ()) -> list[Note]:
    """Those a message could be about. `notes`: newest first. `closest`: IDs found by meaning.

    By meaning, by words and the newest in turn, so that none of the three keeps the others out:
    words find names and numbers, and "that thing from yesterday" has neither.
    """
    known = {n.id: n for n in notes}
    ways = [[known[i] for i in closest if i in known], by_words(notes, text), list(notes)]
    found: dict[str, Note] = {}
    for place in range(OFFERED):
        for way in ways:
            if place < len(way) and len(found) < OFFERED:
                found.setdefault(way[place].id, way[place])
    return list(found.values())
