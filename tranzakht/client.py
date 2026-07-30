from decimal import Decimal
from numbers import Real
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
# "moncash" redirects to MonCash's own domain; "lakaypay_card" is a Tranzak-hosted
# card checkout page (single payment or recurring subscription billing).
SUPPORTED_PAYMENT_METHODS = {"moncash", "lakaypay_card"}
SUPPORTED_PAYMENT_STATUSES = {"pending", "processing", "completed", "failed"}
SUPPORTED_RECURRING_INTERVALS = {"daily", "weekly", "monthly", "yearly"}
SUPPORTED_SUBSCRIPTION_STATUSES = {"active", "past_due", "cancelled"}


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
                "X-Api-Key": self.api_key,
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

    def _validate_create_payment(
        self,
        amount: Any,
        currency: str,
        payment_method: str,
        recurring: Optional[bool],
        recurring_interval: Optional[str],
    ) -> None:
        errors: Dict[str, Any] = {}

        # The API expects the amount in the currency's real unit (e.g. 250 or
        # 250.50 HTG), never in cents/centimes, minimum 1.
        if isinstance(amount, bool) or not isinstance(amount, (int, float, Decimal, Real)) or amount < 1:
            errors["amount"] = ["Amount must be a positive number (real currency unit, not cents), minimum 1."]
        if currency not in SUPPORTED_CURRENCIES:
            errors["currency"] = [f"Currency must be one of: {', '.join(sorted(SUPPORTED_CURRENCIES))}."]
        if payment_method not in SUPPORTED_PAYMENT_METHODS:
            errors["payment_method"] = [
                f"Payment method must be one of: {', '.join(sorted(SUPPORTED_PAYMENT_METHODS))}."
            ]
        if recurring:
            if payment_method != "lakaypay_card":
                errors["recurring"] = ["Recurring billing is only available for payment_method='lakaypay_card'."]
            if recurring_interval not in SUPPORTED_RECURRING_INTERVALS:
                errors["recurring_interval"] = [
                    f"recurring_interval is required and must be one of: "
                    f"{', '.join(sorted(SUPPORTED_RECURRING_INTERVALS))}."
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
        amount: Any,
        currency: str,
        payment_method: str,
        customer_name: Optional[str] = None,
        customer_email: Optional[str] = None,
        customer_phone: Optional[str] = None,
        description: Optional[str] = None,
        reference: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        recurring: Optional[bool] = None,
        recurring_interval: Optional[str] = None,
        recurring_interval_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a payment transaction.

        Set `recurring=True` (with `recurring_interval`) to also create a
        recurring subscription from this payment — only supported for
        `payment_method="lakaypay_card"`. The customer sees an explicit consent
        checkbox for recurring billing on the hosted checkout page; there is no
        separate "create subscription" endpoint — a subscription is always born
        from a first successful recurring-flagged payment. Its `subscription_id`
        is returned in `metadata.subscription_id` of the `payment.success`
        webhook for that first payment (see `get_subscription`).

        Note: unlike every other endpoint of this API, the response here is
        NOT wrapped in a `data` key — fields are at the root of the returned dict.
        """
        self._validate_create_payment(amount, currency, payment_method, recurring, recurring_interval)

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
        if recurring:
            payload["recurring"] = True
            payload["recurring_interval"] = recurring_interval
            payload["recurring_interval_count"] = recurring_interval_count or 1

        return self._request("POST", "/payments", json=payload)

    def list_payments(
        self,
        status: Optional[str] = None,
        payment_method: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        per_page: int = 20,
    ) -> Dict[str, Any]:
        """
        Retrieve a paginated list of payments.

        `from_date`/`to_date` are `YYYY-MM-DD` strings, filtered on `created_at`.
        `per_page` is capped at 100 by the API.
        """
        errors: Dict[str, Any] = {}
        if isinstance(per_page, bool) or not isinstance(per_page, int) or not 1 <= per_page <= 100:
            errors["per_page"] = ["per_page must be an integer between 1 and 100."]
        if status is not None and status not in SUPPORTED_PAYMENT_STATUSES:
            errors["status"] = [f"Status must be one of: {', '.join(sorted(SUPPORTED_PAYMENT_STATUSES))}."]
        if payment_method is not None and payment_method not in SUPPORTED_PAYMENT_METHODS:
            errors["payment_method"] = [
                f"Payment method must be one of: {', '.join(sorted(SUPPORTED_PAYMENT_METHODS))}."
            ]
        if errors:
            raise ValidationError("Invalid payment list request.", errors=errors)

        params: Dict[str, Any] = {"per_page": per_page}
        if status:
            params["status"] = status
        if payment_method:
            params["payment_method"] = payment_method
        if from_date:
            params["from_date"] = from_date
        if to_date:
            params["to_date"] = to_date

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
        Force real-time verification of a payment status with the provider
        (e.g. re-asks MonCash), rather than just reading the last known stored
        status like `get_payment` does. Useful for reconciliation or when you
        suspect a webhook was missed.
        """
        encoded_transaction_id = self._quote_path_value(transaction_id, "transaction_id")
        return self._request("POST", f"/payments/{encoded_transaction_id}/verify")

    def get_subscription(self, subscription_id: str) -> Dict[str, Any]:
        """
        Retrieve a recurring subscription (`SUB_...` id) created from a first
        `lakaypay_card` payment with `recurring=True`.
        """
        encoded_subscription_id = self._quote_path_value(subscription_id, "subscription_id")
        return self._request("GET", f"/subscriptions/{encoded_subscription_id}")

    def list_subscriptions(
        self,
        status: Optional[str] = None,
        per_page: int = 20,
    ) -> Dict[str, Any]:
        """
        Retrieve a paginated list of subscriptions. Same shape as `list_payments`.
        """
        errors: Dict[str, Any] = {}
        if isinstance(per_page, bool) or not isinstance(per_page, int) or not 1 <= per_page <= 100:
            errors["per_page"] = ["per_page must be an integer between 1 and 100."]
        if status is not None and status not in SUPPORTED_SUBSCRIPTION_STATUSES:
            errors["status"] = [
                f"Status must be one of: {', '.join(sorted(SUPPORTED_SUBSCRIPTION_STATUSES))}."
            ]
        if errors:
            raise ValidationError("Invalid subscription list request.", errors=errors)

        params: Dict[str, Any] = {"per_page": per_page}
        if status:
            params["status"] = status

        return self._request("GET", "/subscriptions", params=params)

    def cancel_subscription(self, subscription_id: str) -> Dict[str, Any]:
        """
        Cancel a recurring subscription — stops future charges immediately.
        Idempotent: calling this on an already-cancelled subscription returns
        the same payload (HTTP 200) instead of raising.
        """
        encoded_subscription_id = self._quote_path_value(subscription_id, "subscription_id")
        return self._request("POST", f"/subscriptions/{encoded_subscription_id}/cancel")
