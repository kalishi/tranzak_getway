from typing import Dict, Any, Optional

class TranzakError(Exception):
    """
    Base exception class for all Tranzak related errors.

    Attributes:
        message (str): The error message.
        response (Optional[Dict[str, Any]]): The raw JSON response from the API, if available.
        status_code (Optional[int]): The HTTP status code of the response.
    """
    def __init__(self, message: str, response: Optional[Dict[str, Any]] = None, status_code: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.response = response
        self.status_code = status_code


class AuthenticationError(TranzakError):
    """
    Raised when the API key is invalid or missing (HTTP 401).
    """
    pass


class ValidationError(TranzakError):
    """
    Raised when the request data is invalid (HTTP 422).

    Attributes:
        errors (Dict[str, Any]): A dictionary containing specific field errors.
    """
    def __init__(self, message: str, errors: Optional[Dict[str, Any]] = None, response: Optional[Dict[str, Any]] = None):
        super().__init__(message, response, 422)
        self.errors = errors or {}

    def __str__(self):
        if self.errors:
            return f"{self.message} - Validation Details: {self.errors}"
        return self.message


class RateLimitError(TranzakError):
    """
    Raised when the API rate limit is exceeded (HTTP 429).

    Attributes:
        retry_after (Optional[int]): Time in seconds to wait before retrying, if provided.
    """
    def __init__(self, message: str, retry_after: Optional[int] = None, response: Optional[Dict[str, Any]] = None):
        super().__init__(message, response, 429)
        self.retry_after = retry_after


class NetworkError(TranzakError):
    """
    Raised when the request fails before a Tranzak API response is received.
    """
    pass


class NotFoundError(TranzakError):
    """
    Raised when the requested resource (e.g., transaction or reference) is not found (HTTP 404).
    """
    pass


class ServerError(TranzakError):
    """
    Raised when the Tranzak API encounters an internal server error (HTTP 500+).
    """
    pass
