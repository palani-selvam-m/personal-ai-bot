"""So that one piece of work is done by one server at a time."""

from contextlib import AbstractAsyncContextManager
from typing import Protocol


class Turns(Protocol):
    def only(self, name: str) -> AbstractAsyncContextManager[bool]:
        """True for whoever may do it now. False: another server is at it."""
        ...
