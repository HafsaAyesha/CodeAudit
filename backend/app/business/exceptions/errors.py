"""Business errors.

Services and workflows raise ``BusinessError`` with a kind, a machine-readable code and a
user-facing message. The business layer knows nothing about HTTP: the presentation layer's
exception handler (``presentation/exception_handlers``) turns each kind into a status code and
the JSON body ``{"detail": {"code", "message", "fields"?, ...}}``.
"""

from enum import Enum


class ErrorKind(Enum):
    BAD_REQUEST = "bad_request"
    UNAUTHENTICATED = "unauthenticated"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    GONE = "gone"
    INVALID = "invalid"
    LOCKED = "locked"
    UPSTREAM_ERROR = "upstream_error"
    UNAVAILABLE = "unavailable"
    UPSTREAM_TIMEOUT = "upstream_timeout"


class BusinessError(Exception):
    def __init__(
        self,
        kind: ErrorKind,
        code: str,
        message: str,
        fields: dict[str, str] | None = None,
        **extra: object,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message
        self.fields = fields
        self.extra = extra

    @property
    def detail(self) -> dict[str, object]:
        detail: dict[str, object] = {"code": self.code, "message": self.message, **self.extra}
        if self.fields:
            detail["fields"] = self.fields
        return detail


class DuplicateRecord(Exception):
    """A unique constraint rejected the write (for example two sign-ups with one email).

    Raised by the persistence layer and handled by business services."""
