class DomainError(Exception):
    """Base class for domain errors."""


class ForeignKnowledge(DomainError):
    """Something of another identity turned up. Never carry on after this."""


class Busy(DomainError):
    """The model cannot be reached or is at its limit. The same thing can work in a minute."""
