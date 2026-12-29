"""Encrypts what was saved as readable text before 006_identity.sql."""

import asyncpg
from cryptography.fernet import InvalidToken

from assistant.domain.errors import DomainError
from assistant.infrastructure.security.knowledge_keys import KnowledgeKeys
from assistant.infrastructure.security.token_store import TokenStore

AFTER = "006_identity.sql"
CHAT = "(select user_id from conversations where id = t.conversation_id)"
JOB = "(select user_id from jobs where id = t.job_id)"
# table -> (whose key it gets, its texts)
TEXTS = {
    "memories": ("t.user_id", ("title", "use_when", "content")),
    "conversations": ("t.user_id", ("title",)),
    "messages": (CHAT, ("content", "warnings")),
    "jobs": ("t.user_id", ("title", "details", "progress", "result")),
    "job_messages": (JOB, ("text",)),
    "bot_requests": ("t.owner", ("question", "draft", "note", "answer")),
}


async def seal_texts(db: asyncpg.Connection, store: TokenStore) -> None:
    """Runs once, in the same transaction as the migration, so it happens fully or not at all."""
    await _check_key(db, store)
    keys = KnowledgeKeys(store)
    for table, (whose, texts) in TEXTS.items():
        rows = await db.fetch(f"select {whose} as whose, t.id, {', '.join(texts)} from {table} t")
        changes = ", ".join(f"{text} = ${i}" for i, text in enumerate(texts, 2))
        for row in rows:
            seal = keys.of(str(row["whose"])).seal
            sealed = [
                [seal(part) for part in row[text]]
                if isinstance(row[text], list)
                else seal(row[text])
                for text in texts
            ]
            await db.execute(f"update {table} set {changes} where id = $1", row["id"], *sealed)


async def _check_key(db: asyncpg.Connection, store: TokenStore) -> None:
    """With a wrong key the texts would be lost, so it must open what is stored already."""
    rows = await db.fetch(
        "select value from connections union all select value from app_connections"
    )
    try:
        for row in rows:
            store.open(row["value"])
    except InvalidToken as error:
        raise DomainError(
            "Nothing was changed: the saved connections were encrypted with another key. "
            "Set ENCRYPTION_KEY in .env to the key they were saved with."
        ) from error
