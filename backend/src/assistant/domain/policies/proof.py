"""Which facts of an answer are nowhere in what it was made from. Plain code, no AI.

Only what has one right spelling can be compared: dates, record numbers, addresses, amounts and
full names. A small count is left out, because the model may have counted. What is not found is not
wrong yet: it can be a sum or a day that was worked out. So this only says where to look closer.
"""

import re
from collections.abc import Iterable
from datetime import date, timedelta

MAX_DOUBTS = 12
MONTHS = {
    name: number
    for number, names in enumerate(
        ("jan january", "feb february", "mar march", "apr april", "may", "jun june", "jul july",
         "aug august", "sep sept september", "oct october", "nov november", "dec december"), 1,
    )
    for name in names.split()
}  # fmt: skip
# With a capital: "may" is mostly no month.
_MONTH = "|".join(f"{m.title()}|{m.upper()}" for m in sorted(MONTHS, key=len, reverse=True))
ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?=\b|T)(T|\s\d{2}:)?")
DAY_FIRST = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?[\s-]+({_MONTH})\b\.?(?:,?[\s-]+(\d{{4}})\b)?"
)
MONTH_FIRST = re.compile(
    rf"\b({_MONTH})\b\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)(?:,?\s+(\d{{4}})\b)?"
)
SLASHED = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
RECORD = re.compile(r"\b[A-Z][A-Z0-9]*(?:[-/][A-Z0-9]+)*[-/]\d[A-Z0-9]*(?:[-/][A-Z0-9]+)*\b")
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NUMBER = re.compile(
    r"(?<![\w.,:/-])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w:/]|[.,-]\d)"
    r"(\s?(?:%|percent\b|hours?\b|hrs?\b|days?\b|minutes?\b))?", re.I,
)  # fmt: skip
BEFORE_MONEY = re.compile(r"(?:[$€£₹]|\b(?:INR|USD|EUR|Rs\.?))\s?$", re.I)
NAME = re.compile(r"\b[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){1,2}\b")
LINK = re.compile(r"\]\([^)]*\)|https?://\S+|`[^`]*`")
HEADING = re.compile(r"^\s*(?:#+ .*|\*\*[^*\n]+\*\*:?|\|.*\|\s*\n\s*\|[\s:|-]+\|)\s*$", re.M)
LABEL = re.compile(r"\*\*[^*\n]+?:?\*\*:?|^\s*(?:[-*]\s+)?[A-Z][\w ]{2,40}:", re.M)

Day = tuple[int | None, int, int]  # year (if it was said), month, day


def unproven(answer: str, evidence: Iterable[str], today: date | None = None) -> list[str]:
    """The facts of `answer`, as it words them, that `evidence` does not hold."""
    known = "\n".join(evidence)
    text = LINK.sub(" ", answer)
    found = [
        *_dates(text, known, today or date.today()),
        *_exact(RECORD, _without(text, ADDRESS), known),
        *_exact(ADDRESS, text, known),
        *_numbers(text, known),
        *_names(text, known),
    ]
    return list(dict.fromkeys(found))[:MAX_DOUBTS]


def _without(text: str, *patterns: re.Pattern) -> str:
    for pattern in patterns:
        text = pattern.sub(" ", text)
    return text


def _exact(pattern: re.Pattern, text: str, known: str) -> list[str]:
    known = known.casefold()
    return [m.group() for m in pattern.finditer(text) if m.group().casefold() not in known]


def _days(text: str) -> list[tuple[str, list[Day], bool]]:
    """Every date with how it was written, what it can mean, and whether a time follows."""
    found = []
    for m in ISO.finditer(text):
        found.append((m.group()[:10], [(int(m[1]), int(m[2]), int(m[3]))], bool(m[4])))
    for m in DAY_FIRST.finditer(text):
        day = (int(m[3]) if m[3] else None, MONTHS[m[2].lower()], int(m[1]))
        found.append((m.group().strip(" ."), [day], True))
    for m in MONTH_FIRST.finditer(text):
        day = (int(m[3]) if m[3] else None, MONTHS[m[1].lower()], int(m[2]))
        found.append((m.group().strip(" ."), [day], True))
    for m in SLASHED.finditer(text):  # which comes first differs from place to place
        a, b, year = int(m[1]), int(m[2]), int(m[3])
        found.append((m.group(), [(year, b, a), (year, a, b)], False))
    return found


def _dates(text: str, known: str, today: date) -> list[str]:
    seen: set[Day] = set()
    for near in (-1, 0, 1):
        seen.add(_of(today + timedelta(days=near)))
    for _, meant, timed in _days(known):
        for day in meant:
            seen.add(day)
            # A record's time can be in another time zone than the user, whose day is then next.
            if timed and day[0] and (moved := _moved(day)):
                seen.add(moved)
    without_year = {day[1:] for day in seen}
    unsaid = {day[1:] for day in seen if day[0] is None}

    def fine(day: Day) -> bool:
        return day in seen or day[1:] in (without_year if day[0] is None else unsaid)

    return [said for said, meant, _ in _days(text) if not any(map(fine, meant))]


def _of(day: date) -> Day:
    return day.year, day.month, day.day


def _moved(day: Day) -> Day | None:
    try:
        return _of(date(*day) + timedelta(days=1))
    except (ValueError, OverflowError):
        return None


def _plain(number: str) -> float:
    return float(number.replace(",", ""))


def _numbers(text: str, known: str) -> list[str]:
    dates = ISO, DAY_FIRST, MONTH_FIRST, SLASHED
    text = _without(text, *dates, RECORD, ADDRESS)
    known = _without(known, ISO, RECORD)  # a part of an ID or a date is no number
    # In the records a number can stand right next to other signs, as in "hours":7.5,
    seen = {_plain(n) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", known)}
    seen |= {_plain(n) for n in re.findall(r"\d+(?:\.\d+)?", known)}
    found = []
    for m in NUMBER.finditer(text):
        value = _plain(m[1])
        money = BEFORE_MONEY.search(text[: m.start()])
        year = "." not in m[1] and "," not in m[1] and 1990 <= value <= 2100 and not m[2]
        counts = value < 100 and "." not in m[1] and not m[2] and not money
        if value not in seen and not counts and (money or not year):
            found.append(m.group().strip())
    return found


def _names(text: str, known: str) -> list[str]:
    """Full names of which not even one word is known. Headings and labels are no names."""
    words = set(re.findall(r"\w+", known.casefold()))
    text = _without(text, HEADING, LABEL, DAY_FIRST, MONTH_FIRST)
    return [
        " ".join(m.group().split())
        for m in NAME.finditer(text)
        if not any(word in words for word in m.group().casefold().split())
    ]


def excerpt(texts: Iterable[str], most: int) -> str:
    """All of them within so many characters, each cut to a fair part. Short ones leave room."""
    texts = [t for t in texts if t.strip()]
    left, cut = most, {}
    for place, (n, text) in enumerate(sorted(enumerate(texts), key=lambda item: len(item[1]))):
        share = left // (len(texts) - place)
        cut[n] = text if len(text) <= share else f"{text[:share]} [cut]"
        left -= min(len(text), share)
    return "\n\n".join(cut[n] for n in sorted(cut))
