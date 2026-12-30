"""Signed passes: what shows a bot who is asking. One asker, one bot, one minute, one use."""

import base64
import hashlib
import hmac
import json
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken

from assistant.infrastructure.security.token_store import TokenStore

SECONDS = 60


class Passes:
    def __init__(self, store: TokenStore) -> None:
        self._store = store
        self._used: dict[str, float] = {}  # pass -> when it can be forgotten

    def issue(self, requester: str, bot_id: str, leg: str = "") -> str:
        """`leg`: the step of a question that is passed on, which says for whom it is."""
        content = {"from": requester, "to": bot_id, "leg": leg, "id": secrets.token_urlsafe(12)}
        return self._cipher().encrypt(json.dumps(content).encode()).decode()

    def read(self, given: str, bot_id: str) -> tuple[str, str]:
        """Who is asking and for which step, or nobody if the pass is not good for this bot now."""
        try:
            content = json.loads(self._cipher().decrypt(given.encode(), ttl=SECONDS))
        except (InvalidToken, UnicodeError, ValueError):
            return "", ""
        now = time.monotonic()
        self._used = {key: until for key, until in self._used.items() if until > now}
        if content["to"] != bot_id or content["id"] in self._used:
            return "", ""
        self._used[content["id"]] = now + 2 * SECONDS
        return content["from"], content["leg"]

    def _cipher(self) -> Fernet:
        # A key of its own, so that a pass is never good as a sign-in, or the other way round.
        key = hmac.new(self._store.key(), b"pass between bots", hashlib.sha256).digest()
        return Fernet(base64.urlsafe_b64encode(key))
