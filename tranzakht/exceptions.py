from typing import Any, Dict, Optional


class TranzakError(Exception):
    """
    Base exception class for all Tranzak related errors.

    Attributes:
        message: Human-readable error message (meant for you, not for your customers).
        response: The raw JSON response from the API, if available.
        status_code: The HTTP status code of the response, if there was one.
        code: The stable error code of the API (its `error` field), e.g.
            "amount_too_low" or "idempotency_key_reused". Branch on this one.
        retry_after: Seconds to wait before retrying, when the API gave a delay.
    """

    def __init__(
        self,
        message: str,
        response: Optional[Dict[str, Any]] = None,
        status_code: Optional[int] = None,
        retry_after: Optional[int] = None,
    ):
        super().__init__(message)
        self.message = message
        self.response = response
        self.status_code = status_code
        self.retry_after = retry_after

    @property
    def code(self) -> Optional[str]:
        value = self.response.get("error") if isinstance(self.response, dict) else None
        return value if isinstance(value, str) else None


class AuthenticationError(TranzakError):
    """Raised when the API key is invalid or missing (HTTP 401). Do not retry in a loop."""


class PermissionDeniedError(TranzakError):
    """
    Raised when the key is valid but the action is not allowed (HTTP 403), e.g.
    `payment_method_not_approved`, `events_test_only`, `split_not_enabled`.
    """


class ValidationError(TranzakError):
    """
    Raised when the request data is invalid: refused locally, or by the API (HTTP 422).

    Attributes:
        errors: A dictionary containing specific field errors.
    """

    def __init__(
        self,
        message: str,
        errors: Optional[Dict[str, Any]] = None,
        response: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message, response, 422)
        self.errors = errors or {}

    def __str__(self) -> str:
        if self.errors:
            return f"{self.message} - Validation Details: {self.errors}"
        return self.message


class ConflictError(TranzakError):
    """
    Raised when the request conflicts with the current state (HTTP 409), e.g.
    `idempotency_in_progress`, `payment_not_cancelable`, `reference_conflict`.
    """


class RateLimitError(TranzakError):
    """Raised when the API rate limit is exceeded (HTTP 429). See `retry_after`."""

    def __init__(
        self,
        message: str,
        retry_after: Optional[int] = None,
        response: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message, response, 429, retry_after)


class NetworkError(TranzakError):
    """
    Raised when no Tranzak API response was received (timeout, DNS, TLS...).

    The outcome of a write is then UNKNOWN: it may have reached Tranzak. Retry
    with the same idempotency key, or look the payment up by reference first.
    """


class NotFoundError(TranzakError):
    """Raised when the requested resource is not found (HTTP 404)."""


class ServerError(TranzakError):
    """Raised when the Tranzak API encounters an internal server error (HTTP 500+)."""


class SignatureVerificationError(TranzakError):
    """
    Raised when a webhook or a return URL is not authentic. Answer HTTP 403 and
    ignore its content.
    """
