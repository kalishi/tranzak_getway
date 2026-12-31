from datetime import date
from typing import Any, Dict, Iterator, Optional, Union

from ._http import Transport
from ._validation import (
    Number,
    check_amount,
    check_choice,
    check_currency,
    check_integer,
    check_metadata,
    check_text,
    date_param,
    idempotency_headers,
    json_number,
    path_segment,
    raise_if,
)
from .cards import Cards
from .exceptions import TranzakError
from .payouts import Payouts
from .split import Split
from .tranzak_pay import TranzakPay

BASE_URL = "https://api.tranzak.co/api/gateway/v1"
SUPPORTED_CURRENCIES = {"HTG", "USD"}
# "moncash" and "natcash" redirect to the provider. "card" is an embedded widget with
# create_payment(), or a Tranzak-hosted page with create_checkout_session().
# "lakaypay_card" still answers but is no longer in the public documentation.
SUPPORTED_PAYMENT_METHODS = {"moncash", "natcash", "card", "lakaypay_card"}
SUPPORTED_CHECKOUT_METHODS = {"moncash", "natcash", "card"}
SUPPORTED_PAYMENT_STATUSES = {"pending", "processing", "completed", "failed", "refunded"}
SUPPORTED_RECURRING_INTERVALS = {"daily", "weekly", "monthly", "yearly"}
SUPPORTED_SUBSCRIPTION_STATUSES = {"active", "past_due", "cancelled"}


class TranzakClient:
    """
    Client for the Tranzak API. Server-side only: never ship your API key to a
    browser or a mobile app.

    Args:
        api_key: Tranzak live (`tk_live_...`) or test (`tk_test_...`) API key.
        base_url: Base URL of the gateway API. Must be https, except on localhost.
        timeout: Request timeout in seconds.

    Attributes:
        tranzak_pay: Card payments by QR code, with refunds.
        split: Marketplaces, one payment shared between sellers, with refunds.
        cards: Virtual USD cards (live keys only).
        payouts: Send gourdes to MonCash and NatCash accounts (live keys only).
    """

    def __init__(self, api_key: str, base_url: str = BASE_URL, timeout: float = 15):
        self._transport = Transport(api_key, base_url, timeout)
        self.tranzak_pay = TranzakPay(self._transport, f"{self._transport.base_url}/tranzak-pay")
        self.split = Split(self._transport, f"{self._transport.origin}/api/split/v1")
        self.cards = Cards(self._transport, f"{self._transport.origin}/api/cards/v1")
        self.payouts = Payouts(self._transport, f"{self._transport.origin}/api/treasury/v1")

    def __repr__(self) -> str:
        mode = "test" if self.is_test_mode else "live"
        return f"<TranzakClient mode={mode} base_url={self.base_url!r}>"

    def __enter__(self) -> "TranzakClient":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP connections."""
        self._transport.session.close()

    @property
    def api_key(self) -> str:
        """The API key. Never log it."""
        return self._transport.api_key

    @property
    def base_url(self) -> str:
        """The address of the gateway API."""
        return self._transport.base_url

    @property
    def timeout(self) -> float:
        """The timeout of each request, in seconds."""
        return self._transport.timeout

    @property
    def is_test_mode(self) -> bool:
        """True when the key is a sandbox key: no real money moves."""
        return self.api_key.startswith("tk_test_")

    def _request(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        return self._transport.request(method, f"{self.base_url}{path}", **kwargs)

    # ------------------------------------------------------------- payments

    def _payment_payload(
        self,
        methods: Any,
        amount: Any,
        currency: str,
        payment_method: str,
        customer_name: Optional[str],
        customer_email: Optional[str],
        customer_phone: Optional[str],
        description: Optional[str],
        reference: Optional[str],
        metadata: Optional[Dict[str, Any]],
        errors: Dict[str, Any],
    ) -> Dict[str, Any]:
        value = check_amount(errors, "amount", amount, minimum=1)
        check_currency(errors, currency)
        check_choice(errors, "payment_method", payment_method or "", methods)
        check_text(errors, "customer_name", customer_name, 255, required=True)
        check_text(errors, "customer_email", customer_email, 255)
        check_text(errors, "customer_phone", customer_phone, 20)
        check_text(errors, "description", description, 500)
        check_text(errors, "reference", reference, 255)
        check_metadata(errors, metadata)
        raise_if(errors, "Invalid payment request.")
        assert value is not None

        payload: Dict[str, Any] = {
            "amount": json_number(value),
            "currency": currency,
            "payment_method": payment_method,
            "customer_name": customer_name,
        }
        optional = {
            "customer_email": customer_email,
            "customer_phone": customer_phone,
            "description": description,
            "reference": reference,
            "metadata": metadata,
        }
        payload.update({key: item for key, item in optional.items() if item is not None})
        return payload

    def create_payment(
        self,
        amount: Number,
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

        `customer_name` is required by the API. Redirect the customer to
        `payment_url`, except for "card", which returns `client_secret` and
        `publishable_key` for the embedded widget.

        This endpoint has NO idempotency: after a NetworkError, a second call may
        charge twice. Prefer `create_checkout_session()` with an `idempotency_key`,
        or look the payment up with `get_payment_by_reference()` first.

        Read `amount` and `currency` from the response: a USD price paid with
        MonCash or NatCash is converted and charged in HTG.

        `recurring=True` (with `recurring_interval`) also creates a subscription. It
        is only supported for `payment_method="lakaypay_card"`; neither is part of
        the public Tranzak documentation any more.

        Note: the response here is NOT wrapped in a `data` key.
        """
        errors: Dict[str, Any] = {}
        if recurring:
            if payment_method != "lakaypay_card":
                errors["recurring"] = ["Recurring billing is only available for payment_method='lakaypay_card'."]
            check_choice(errors, "recurring_interval", recurring_interval or "", SUPPORTED_RECURRING_INTERVALS)
            if recurring_interval_count is not None:
                check_integer(errors, "recurring_interval_count", recurring_interval_count, 1)
        payload = self._payment_payload(
            SUPPORTED_PAYMENT_METHODS, amount, currency, payment_method, customer_name,
            customer_email, customer_phone, description, reference, metadata, errors,
        )
        if recurring:
            payload["recurring"] = True
            payload["recurring_interval"] = recurring_interval
            payload["recurring_interval_count"] = recurring_interval_count or 1

        return self._request("POST", "/payments", json_body=payload)

    def list_payments(
        self,
        status: Optional[str] = None,
        payment_method: Optional[str] = None,
        from_date: Union[str, date, None] = None,
        to_date: Union[str, date, None] = None,
        per_page: int = 20,
        page: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Retrieve a paginated list of payments, newest first.

        `from_date`/`to_date` are dates or `YYYY-MM-DD` strings, filtered on `created_at`.
        `per_page` is capped at 100 by the API.
        """
        errors: Dict[str, Any] = {}
        check_integer(errors, "per_page", per_page, 1, 100)
        if page is not None:
            check_integer(errors, "page", page, 1)
        check_choice(errors, "status", status, SUPPORTED_PAYMENT_STATUSES)
        check_choice(errors, "payment_method", payment_method, SUPPORTED_PAYMENT_METHODS)
        start = date_param(errors, "from_date", from_date)
        end = date_param(errors, "to_date", to_date)
        raise_if(errors, "Invalid payment list request.")

        params = {
            "per_page": per_page,
            "status": status,
            "payment_method": payment_method,
            "from_date": start,
            "to_date": end,
            "page": page,
        }
        return self._request("GET", "/payments", params={k: v for k, v in params.items() if v is not None})

    def iter_payments(self, **filters: Any) -> Iterator[Dict[str, Any]]:
        """Iterate over every payment of every page. Same filters as `list_payments`."""
        filters.setdefault("per_page", 100)
        page = filters.pop("page", None) or 1
        while True:
            result = self.list_payments(page=page, **filters)
            pagination = result.get("pagination") or {}
            if pagination.get("current_page", page) != page:
                raise TranzakError(f"The Tranzak API did not return page {page}.", response=result)
            yield from result.get("data") or []
            if page >= (pagination.get("last_page") or 1):
                return
            page += 1

    def get_payment(self, transaction_id: str) -> Dict[str, Any]:
        """Retrieve a payment by Tranzak transaction ID."""
        return self._request("GET", f"/payments/{path_segment(transaction_id, 'transaction_id')}")

    def get_payment_by_reference(self, reference: str) -> Dict[str, Any]:
        """
        Retrieve a payment by your custom order reference.

        Tranzak does not enforce unique references: use one per order.
        """
        return self._request("GET", f"/payments/reference/{path_segment(reference, 'reference')}")

    def verify_payment(self, transaction_id: str) -> Dict[str, Any]:
        """
        Force real-time verification of a payment status with the provider
        (e.g. re-asks MonCash), rather than just reading the last known stored
        status like `get_payment` does. Useful for reconciliation or when you
        suspect a webhook was missed. Only trust `data.status`.
        """
        return self._request("POST", f"/payments/{path_segment(transaction_id, 'transaction_id')}/verify")

    # ---------------------------------------------------- checkout sessions

    def create_checkout_session(
        self,
        amount: Number,
        currency: str,
        payment_method: str,
        customer_name: str,
        customer_email: Optional[str] = None,
        customer_phone: Optional[str] = None,
        description: Optional[str] = None,
        reference: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        platform: Optional[str] = None,
        platform_version: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create a payment with a hosted `payment_url` for every method, card included.

        Send one `idempotency_key` per order attempt: retrying with the same key
        after a timeout returns the same session and never charges twice.
        The response is NOT wrapped in a `data` key.
        """
        errors: Dict[str, Any] = {}
        check_text(errors, "platform", platform, 32)
        check_text(errors, "platform_version", platform_version, 32)
        payload = self._payment_payload(
            SUPPORTED_CHECKOUT_METHODS, amount, currency, payment_method, customer_name,
            customer_email, customer_phone, description, reference, metadata, errors,
        )
        if platform is not None:
            payload["platform"] = platform
        if platform_version is not None:
            payload["platform_version"] = platform_version
        headers = idempotency_headers(idempotency_key)
        return self._request("POST", "/checkout-sessions", json_body=payload, headers=headers)

    def get_checkout_session(self, session_id: str) -> Dict[str, Any]:
        """Retrieve a checkout session (`cs_...`). Does not contact the provider."""
        return self._request("GET", f"/checkout-sessions/{path_segment(session_id, 'session_id')}")

    # --------------------------------------------------------- information

    def list_payment_methods(self) -> Dict[str, Any]:
        """List the methods your key can use right now, with their currencies and limits."""
        return self._request("GET", "/payment-methods")

    def get_exchange_rate(self, amount: Optional[Number] = None) -> Dict[str, Any]:
        """
        Read the HTG per USD rate and the card minimum. `amount` is an optional HTG
        amount to convert to USD.
        """
        params = None
        if amount is not None:
            errors: Dict[str, Any] = {}
            value = check_amount(errors, "amount", amount, minimum=0)
            raise_if(errors, "Invalid exchange rate request.")
            assert value is not None
            params = {"amount": json_number(value)}
        return self._request("GET", "/exchange-rate", params=params)

    def health(self) -> Dict[str, Any]:
        """Check that the API is reachable and accepts your key."""
        return self._request("GET", "/health")

    # ------------------------------------------------------ sandbox events

    def list_events(self, after: Optional[str] = None, limit: int = 50) -> Dict[str, Any]:
        """
        Read finished TEST payments as webhook-like events, oldest first, to develop
        without a public URL. Live keys raise PermissionDeniedError.

        Keep `next_cursor` and pass it as `after` on the next call.
        """
        errors: Dict[str, Any] = {}
        check_integer(errors, "limit", limit, 1, 100)
        check_text(errors, "after", after, 1000)
        raise_if(errors, "Invalid events request.")
        params: Dict[str, Any] = {"limit": limit}
        if after:
            params["after"] = after
        return self._request("GET", "/events", params=params)

    def iter_events(self, after: Optional[str] = None, limit: int = 100) -> Iterator[Dict[str, Any]]:
        """Iterate over every sandbox event available now."""
        while True:
            result = self.list_events(after=after, limit=limit)
            yield from result.get("data") or []
            cursor = result.get("next_cursor")
            if not result.get("has_more") or not cursor or cursor == after:
                return
            after = cursor

    # ------------------------------------------------------- subscriptions

    def get_subscription(self, subscription_id: str) -> Dict[str, Any]:
        """
        Retrieve a recurring subscription (`SUB_...` id) created from a first
        `lakaypay_card` payment with `recurring=True`.
        """
        return self._request("GET", f"/subscriptions/{path_segment(subscription_id, 'subscription_id')}")

    def list_subscriptions(self, status: Optional[str] = None, per_page: int = 20) -> Dict[str, Any]:
        """Retrieve a paginated list of subscriptions. Same shape as `list_payments`."""
        errors: Dict[str, Any] = {}
        check_integer(errors, "per_page", per_page, 1, 100)
        check_choice(errors, "status", status, SUPPORTED_SUBSCRIPTION_STATUSES)
        raise_if(errors, "Invalid subscription list request.")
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
        segment = path_segment(subscription_id, "subscription_id")
        return self._request("POST", f"/subscriptions/{segment}/cancel")
