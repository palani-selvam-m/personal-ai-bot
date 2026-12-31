"""The asker's message stays whole on its way, whoever passes it on.

What is answered already is put between two marks in it, and nothing is ever reworded or cut. A
model only says which words are answered. They count only if they really are in the message, so
at worst something is asked twice, and never lost.
"""

import re

END = "[/RESOLVED]"
MARKED = re.compile(r"\[RESOLVED by [^\]\n]*\].*?\[/RESOLVED\]", re.DOTALL)
REST = (
    "Parts of the message below are answered already. They stand between [RESOLVED by ...] and "
    "[/RESOLVED]: leave those out. Everything else in it is still wanted.\n\n"
)


def find(text: str, part: str) -> tuple[int, int] | None:
    """Where these words stand in the text, if they do so exactly once."""
    words = re.findall(r"\w+", part)
    if not words:
        return None
    found = list(re.finditer(r"\b" + r"\W+".join(map(re.escape, words)) + r"\b", text, re.I))
    return found[0].span() if len(found) == 1 else None


def is_marked(text: str) -> bool:
    return bool(MARKED.search(text))


def mark(text: str, answered: list[str], still: list[str], who: str) -> str:
    """The message with the answered parts marked. Empty if nothing in it can be marked."""
    taken = [m.span() for m in MARKED.finditer(text)]
    for part in still:
        if not (span := find(text, part)):
            # It is not clear what is open, so nothing more counts as answered.
            return text if is_marked(text) else ""
        taken.append(span)
    new = []
    for part in answered:
        span = find(text, part)
        if span and all(span[1] <= start or end <= span[0] for start, end in taken):
            taken.append(span)
            new.append(span)
    who = re.sub(r"[\[\]\s]+", " ", who).strip()
    for start, end in sorted(new, reverse=True):
        text = f"{text[:start]}[RESOLVED by {who}] {text[start:end]} {END}{text[end:]}"
    return text if is_marked(text) else ""
