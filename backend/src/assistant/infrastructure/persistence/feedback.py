import json
from datetime import UTC, datetime
from pathlib import Path

MAX_BYTES = 1_000_000


class FeedbackLog:
    """Ratings of answers. No question or answer text is kept."""

    def __init__(self, data_dir: Path) -> None:
        self._file = data_dir / "feedback.jsonl"

    def add(self, rating: str, tools_used: list[str]) -> None:
        if self._file.exists() and self._file.stat().st_size > MAX_BYTES:
            return
        self._file.parent.mkdir(parents=True, exist_ok=True)
        entry = {"at": datetime.now(UTC).isoformat(), "rating": rating, "tools": tools_used}
        with self._file.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry) + "\n")
