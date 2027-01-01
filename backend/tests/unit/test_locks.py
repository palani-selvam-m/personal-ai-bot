"""What keeps knowledge with its owner in the code. The database's part: integration/test_locks."""

from pathlib import Path

import pytest

import assistant
from assistant.domain.errors import DomainError
from assistant.infrastructure.security.knowledge_keys import KnowledgeKeys
from assistant.infrastructure.security.token_store import TokenStore

CODE = Path(assistant.__file__).parent
# Sign-in and connections, the orchestrator and its chart, the follow-up timer, what migrates, what
# deletes old data, and the record of what the app did, which only administrators read.
MAY_SEE_EVERYONE = {
    "postgres.py", "vault.py", "requests.py", "org_chart.py", "jobs.py", "move_files.py",
    "traces.py", "legs.py", "cleanup.py", "turns.py",
    "arrivals.py", "ratings.py",
    "notes.py",  # which chats have gone quiet, by ID
}  # fmt: skip


def test_only_the_agreed_parts_can_reach_everyones_rows():
    users = {f.name for f in CODE.rglob("*.py") if "system_connection" in f.read_text("utf-8")}
    assert users == MAY_SEE_EVERYONE
    own, registry = (CODE / "infrastructure/persistence/jobs.py").read_text("utf-8").split(
        "class PostgresJobRegistry"
    )
    assert "system_connection" not in own and "system_connection" in registry


def test_a_text_opens_only_for_its_owner(tmp_path):
    keys = KnowledgeKeys(TokenStore(tmp_path))
    sealed = keys.of("a").seal("Pay on Friday")
    assert "Friday" not in sealed and keys.of("a").open(sealed) == "Pay on Friday"
    assert (keys.of("a").seal(""), keys.of("a").open("")) == ("", "")
    for wrong in (keys.of("b"), KnowledgeKeys(TokenStore(tmp_path / "other")).of("a")):
        with pytest.raises(DomainError, match="could not be opened"):
            wrong.open(sealed)
    with pytest.raises(DomainError):
        keys.of("")
