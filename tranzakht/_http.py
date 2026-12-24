"""The only module that talks to the network and that knows the API key."""

import json
import re
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

import requests

from ._validation import is_secure_url
from ._version import __version__
from .exceptions import (
    AuthenticationError,
    ConflictError,
    NetworkError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    TranzakError,
    ValidationError,
)

_VISIBLE_ASCII = re.compile(r"[\x21-\x7e]+")


class Transport:
    def __init__(self, api_key: str, base_url: str, timeout: float):
        if not api_key or not isinstance(api_key, str):
            raise ValueError("api_key must be a non-empty string.")
        # Checked here because `requests` would print the key in its own error message.
        if not _VISIBLE_ASCII.fullmatch(api_key):
            raise ValueError("api_key contains spaces, line breaks or invalid characters.")
        if not base_url or not isinstance(base_url, str):
            raise ValueError("base_url must be a non-empty string.")
        if not is_secure_url(base_url):
            raise ValueError("base_url must use https (http is only accepted for localhost).")
        parts = urlsplit(base_url)
        if parts.query or parts.fragment:
            raise ValueError("base_url must not contain a query string or a fragment.")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not timeout > 0:
            raise ValueError("timeout must be a positive number of seconds.")

        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.origin = f"{parts.scheme}://{parts.netloc}"
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "X-Api-Key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": f"tranzakht-python/{__version__}",
            }
        )

    def request(
        self,
        method: str,
        url: str,
        *,
        json_body: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        kwargs: Dict[str, Any] = {}
        if json_body is not None:
            try:
                json.dumps(json_body, allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise ValidationError(
                    "The request cannot be encoded as JSON.", errors={"body": [str(exc)]}
                ) from exc
            kwargs["json"] = json_body
        if params:
            kwargs["params"] = params
        if headers:
            kwargs["headers"] = headers

        try:
            response = self.session.request(
                method,
                url,
                timeout=self.timeout,
                # `requests` forwards custom headers, X-Api-Key included, to
                # whatever host a redirect points to. The API never redirects.
                allow_redirects=False,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise NetworkError(f"Unable to reach the Tranzak API: {exc}") from exc

        return handle_response(response)


def handle_response(response: requests.Response) -> Dict[str, Any]:
    """Decode API responses and raise the SDK exception matching the HTTP status."""
    status = response.status_code
    try:
        data = response.json()
        is_json = True
    except ValueError:
        data, is_json = {}, False
    if not isinstance(data, dict):
        data = {"data": data}

    if 200 <= status < 300:
        if not is_json:
            # A proxy or maintenance page: never let it pass for an accepted request.
            raise ServerError(
                f"The Tranzak API answered {status} without valid JSON.", response=data, status_code=status
            )
        if data.get("success") is False:
            raise TranzakError(_message(data), response=data, status_code=status)
        return data

    if 300 <= status < 400:
        raise TranzakError(
            f"Unexpected redirect ({status}) from the Tranzak API, not followed. Check base_url.",
            response=data,
            status_code=status,
        )

    message = _message(data)
    if status == 401:
        raise AuthenticationError(message, response=data, status_code=status)
    if status == 403:
        raise PermissionDeniedError(message, response=data, status_code=status)
    if status == 404:
        raise NotFoundError(message, response=data, status_code=status)
    if status == 409:
        raise ConflictError(message, response=data, status_code=status, retry_after=_retry_after(response, data))
    if status == 422:
        raise ValidationError(message, errors=data.get("errors"), response=data)
    if status == 429:
        raise RateLimitError(message, retry_after=_retry_after(response, data), response=data)
    if status >= 500:
        raise ServerError(
            f"Server Error {status}: {message}",
            response=data,
            status_code=status,
            retry_after=_retry_after(response, data),
        )
    raise TranzakError(message, response=data, status_code=status)


def _message(data: Dict[str, Any]) -> str:
    return str(data.get("message") or data.get("error") or "An error occurred with the Tranzak API.")


def _retry_after(response: requests.Response, data: Dict[str, Any]) -> Optional[int]:
    value = data.get("retry_after")
    if value is None:
        value = response.headers.get("Retry-After")
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        return max(0, int(value))
    except (ValueError, OverflowError):
        return None  # The header may also be an HTTP date.


class Resource:
    """Base of the API families that live next to the gateway (Split, Cards...)."""

    def __init__(self, transport: Transport, prefix: str):
        self._transport = transport
        self._prefix = prefix

    def _request(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        return self._transport.request(method, f"{self._prefix}{path}", **kwargs)
