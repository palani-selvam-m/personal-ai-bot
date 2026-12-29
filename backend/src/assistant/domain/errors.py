class DomainError(Exception):
    """Base class for domain errors."""


class ForeignKnowledge(DomainError):
    """Something of another identity turned up. Never carry on after this."""


class Busy(DomainError):
    """The model's limit is reached for the moment. The same thing can work in a minute."""
