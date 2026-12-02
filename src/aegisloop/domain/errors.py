class DomainError(Exception):
    """Base class for expected domain failures."""


class InvalidTransition(DomainError):
    pass


class ResourceNotFound(DomainError):
    pass


class Conflict(DomainError):
    pass


class Forbidden(DomainError):
    pass


class StaleFencingToken(DomainError):
    pass


class ReconcileRequired(DomainError):
    """A non-retryable call lost its outcome; a human or a reconciler must decide."""
