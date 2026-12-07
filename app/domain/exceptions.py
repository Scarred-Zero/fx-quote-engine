class DomainError(Exception):
    """Base class for expected business-rule failures."""


class InvalidQuoteParameters(DomainError):
    pass


class QuoteNotFound(DomainError):
    pass


class TransferNotFound(DomainError):
    pass


class QuoteExpired(DomainError):
    pass


class QuoteAlreadyUsed(DomainError):
    pass


class QuoteConflict(DomainError):
    pass


class IdempotencyConflict(DomainError):
    pass


class InvalidStateTransition(DomainError):
    pass
