class DomainError(Exception):
    """Base class for domain errors."""


class ForeignKnowledge(DomainError):
    """Something of another identity turned up. Never carry on after this."""
