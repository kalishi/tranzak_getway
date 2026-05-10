from typing import Any, Dict, Optional
from urllib.parse import quote

import requests

from .exceptions import (
    AuthenticationError,
    NetworkError,
    NotFoundError,
    RateLimitError,
    ServerError,
    TranzakError,
    ValidationError,
)

BASE_URL = "https://tranzak.mykaypa.com/api/gateway/v1"
SUPPORTED_CURRENCIES = {"HTG", "USD"}
SUPPORTED_PAYMENT_METHODS = {"moncash", "card", "bank_transfer"}
SUPPORTED_PAYMENT_STATUSES = {"pending", "processing", "completed", "failed"}


class TranzakClient:
    """
    Client for the Tranzak API Gateway.

    Args:
        api_key: Tranzak live or test API key.
        base_url: Base URL for the Tranzak API.
        timeout: Request timeout in seconds.
    """

    def __init__(self, api_key: str, base_url: str = BASE_URL, timeout: int = 15):
        if not api_key or not isinstance(api_key, str):
            raise ValueError("api_key must be a non-empty string.")
        if not base_url or not isinstance(base_url, str):
            raise ValueError("base_url must be a non-empty string.")
        if not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout must be a positive number of seconds.")

        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "X-API-Key": self.api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
        )

    def _request(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        try:
            response = self.session.request(
                method,
                f"{self.base_url}{path}",
                timeout=self.timeout,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise NetworkError(f"Unable to reach the Tranzak API: {exc}") from exc

        return self._handle_response(response)

    def _handle_response(self, response: requests.Response) -> Dict[str, Any]:
        """
        Decode API responses and raise the SDK exception matching the HTTP status.
        """
        try:
            data = response.json()
        except ValueError:
            data = {}

        if not isinstance(data, dict):
            data = {"data": data}

        if response.status_code in (200, 201):
            return data

        status = response.status_code
        message = data.get("message") or data.get("error") or "An error occurred with the Tranzak API."

        if status == 401:
            raise AuthenticationError(message, response=data, status_code=status)
        if status == 404:
            raise NotFoundError(message, response=data, status_code=status)
        if status == 422:
            errors = data.get("errors", {})
            raise ValidationError(message, errors=errors, response=data)
        if status == 429:
            retry_after = data.get("retry_after")
            raise RateLimitError(message, retry_after=retry_after, response=data)
        if status >= 500:
            raise ServerError(f"Server Error {status}: {message}", response=data, status_code=status)

        raise TranzakError(message, response=data, status_code=status)

    def _validate_create_payment(self, amount: int, currency: str, payment_method: str) -> None:
        errors: Dict[str, Any] = {}

        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            errors["amount"] = ["Amount must be a positive integer in cents/centimes."]
        if currency not in SUPPORTED_CURRENCIES:
            errors["currency"] = [f"Currency must be one of: {', '.join(sorted(SUPPORTED_CURRENCIES))}."]
        if payment_method not in SUPPORTED_PAYMENT_METHODS:
            errors["payment_method"] = [
                f"Payment method must be one of: {', '.join(sorted(SUPPORTED_PAYMENT_METHODS))}."
            ]

        if errors:
            raise ValidationError("Invalid payment request.", errors=errors)

    def _quote_path_value(self, value: str, field_name: str) -> str:
        if not value or not isinstance(value, str):
            raise ValidationError(
                "Invalid request path value.",
                errors={field_name: [f"{field_name} must be a non-empty string."]},
            )
        return quote(value, safe="")

    def create_payment(
        self,
        amount: int,
        currency: str,
        payment_method: str,
        customer_name: Optional[str] = None,
        customer_email: Optional[str] = None,
        customer_phone: Optional[str] = None,
        description: Optional[str] = None,
        reference: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Create a payment transaction.
        """
        self._validate_create_payment(amount, currency, payment_method)

        payload: Dict[str, Any] = {
            "amount": amount,
            "currency": currency,
            "payment_method": payment_method,
        }

        if customer_name is not None:
            payload["customer_name"] = customer_name
        if customer_email is not None:
            payload["customer_email"] = customer_email
        if customer_phone is not None:
            payload["customer_phone"] = customer_phone
        if description is not None:
            payload["description"] = description
        if reference is not None:
            payload["reference"] = reference
        if metadata is not None:
            payload["metadata"] = metadata

        return self._request("POST", "/payments", json=payload)

    def list_payments(
        self,
        status: Optional[str] = None,
        customer_email: Optional[str] = None,
        reference: Optional[str] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """
        Retrieve a paginated list of payments.
        """
        errors: Dict[str, Any] = {}
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            errors["limit"] = ["Limit must be an integer between 1 and 100."]
        if status is not None and status not in SUPPORTED_PAYMENT_STATUSES:
            errors["status"] = [f"Status must be one of: {', '.join(sorted(SUPPORTED_PAYMENT_STATUSES))}."]
        if errors:
            raise ValidationError("Invalid payment list request.", errors=errors)

        params: Dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        if customer_email:
            params["customer_email"] = customer_email
        if reference:
            params["reference"] = reference

        return self._request("GET", "/payments", params=params)

    def get_payment(self, transaction_id: str) -> Dict[str, Any]:
        """
        Retrieve a payment by Tranzak transaction ID.
        """
        encoded_transaction_id = self._quote_path_value(transaction_id, "transaction_id")
        return self._request("GET", f"/payments/{encoded_transaction_id}")

    def get_payment_by_reference(self, reference: str) -> Dict[str, Any]:
        """
        Retrieve a payment by your custom order reference.
        """
        encoded_reference = self._quote_path_value(reference, "reference")
        return self._request("GET", f"/payments/reference/{encoded_reference}")

    def verify_payment(self, transaction_id: str) -> Dict[str, Any]:
        """
        Force real-time verification of a payment status with the provider.
        """
        encoded_transaction_id = self._quote_path_value(transaction_id, "transaction_id")
        return self._request("POST", f"/payments/{encoded_transaction_id}/verify")
