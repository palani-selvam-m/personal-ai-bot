import hashlib
import secrets
import time
from base64 import urlsafe_b64encode
from collections.abc import Callable
from dataclasses import dataclass

WITHIN = 120  # seconds, from pressing Allow until the assistant's window has signed in


@dataclass(frozen=True)
class _Link:
    user_id: str
    challenge: str
    until: float


def challenge_of(secret: str) -> str:
    return urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()).rstrip(b"=").decode()


class DesktopLinks:
    """Signs the floating assistant in, after its user allowed it in the browser.

    The assistant makes up a secret and sends only its hash along. The browser gives the code to
    a program on the same computer, so a link sent by somebody else signs nobody else in, and a
    code without the secret is worth nothing. Kept in memory: a restart only means asking again.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._links: dict[str, _Link] = {}

    def allow(self, user_id: str, challenge: str) -> str:
        now = self._clock()
        self._links = {code: link for code, link in self._links.items() if link.until > now}
        code = secrets.token_urlsafe(32)
        self._links[code] = _Link(user_id, challenge, now + WITHIN)
        return code

    def claim(self, code: str, secret: str) -> str | None:
        """Whom the code signs in. It works once, also if the secret was wrong."""
        link = self._links.pop(code, None)
        if not link or link.until <= self._clock():
            return None
        same = secrets.compare_digest(link.challenge, challenge_of(secret))
        return link.user_id if same else None
