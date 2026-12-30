class DomainError(Exception):
    """Base class for domain errors."""


class ForeignKnowledge(DomainError):
    """Something of another identity turned up. Never carry on after this."""


class Busy(DomainError):
    """The model cannot be reached or is at its limit. The same thing can work in a minute."""


class NotCompleted(DomainError):
    """A sign-in that was cancelled or refused on the other side."""


class AnotherBrowser(DomainError):
    """A sign-in that came back to a browser that did not start it, or too late."""


class NotAllowed(DomainError):
    """The rules say no. Trying again later changes nothing."""
