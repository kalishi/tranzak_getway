from decimal import Decimal
from typing import Any, Dict, Iterator, List, Optional

from ._http import Resource
from ._validation import (
    Number,
    check_amount,
    check_currency,
    check_integer,
    check_mobile,
    check_text,
    idempotency_headers,
    is_secure_url,
    json_number,
    path_segment,
    raise_if,
)

MAX_SELLERS = 20


class Split(Resource):
    """
    Marketplaces: one payment shared between sellers. Use it as `client.split`.

    Unlike the gateway, successful responses are NOT wrapped in `data`.
    """

    def create_connect_session(self, return_url: str, external_ref: Optional[str] = None) -> Dict[str, Any]:
        """
        Start connecting a seller: send their browser to the returned `url`.

        `return_url` must be on the domain of your website. When the seller comes
        back, read the session with `get_connect_session()`: the query string is
        not proof of anything.
        """
        errors: Dict[str, Any] = {}
        if not is_secure_url(return_url):
            errors["return_url"] = ["return_url must be an https URL (http is only accepted for localhost)."]
        check_text(errors, "external_ref", external_ref, 191)
        raise_if(errors, "Invalid connect session request.")
        payload: Dict[str, Any] = {"return_url": return_url}
        if external_ref is not None:
            payload["external_ref"] = external_ref
        return self._request("POST", "/connect-sessions", json_body=payload)

    def get_connect_session(self, session_id: str) -> Dict[str, Any]:
        """Read a connect session. `seller_id` is set once its status is `completed`."""
        return self._request("GET", f"/connect-sessions/{path_segment(session_id, 'session_id')}")

    def list_sellers(self, page: int = 1) -> Dict[str, Any]:
        """List your sellers, 100 per page, newest first."""
        errors: Dict[str, Any] = {}
        check_integer(errors, "page", page, 1)
        raise_if(errors, "Invalid seller list request.")
        return self._request("GET", "/sellers", params={"page": page})

    def iter_sellers(self) -> Iterator[Dict[str, Any]]:
        """Iterate over every seller of every page."""
        page = 1
        while True:
            result = self.list_sellers(page)
            sellers = result.get("data") or []
            yield from sellers
            if not sellers or not result.get("has_more"):
                return
            page += 1

    def get_seller(self, seller_id: str) -> Dict[str, Any]:
        """Read one seller (`sel_...`)."""
        return self._request("GET", f"/sellers/{path_segment(seller_id, 'seller_id')}")

    def create_payment(
        self,
        amount: Number,
        currency: str,
        sellers: List[Dict[str, Any]],
        reference: Optional[str] = None,
        description: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create a split payment, then send the customer to `checkout_url`.

        `sellers` is a list of 1 to 20 `{"seller_id": "sel_...", "amount": 1000}`,
        whose amounts add up to `amount`. Deliver only on the
        `split.payment.completed` webhook, or when the status is `paid`.
        """
        errors: Dict[str, Any] = {}
        total = check_amount(errors, "amount", amount)
        check_currency(errors, currency)
        check_text(errors, "reference", reference, 255)
        check_text(errors, "description", description, 500)
        shares = self._check_sellers(errors, sellers, total)
        raise_if(errors, "Invalid split payment request.")
        assert total is not None

        payload: Dict[str, Any] = {"amount": json_number(total), "currency": currency, "sellers": shares}
        if reference is not None:
            payload["reference"] = reference
        if description is not None:
            payload["description"] = description
        headers = idempotency_headers(idempotency_key)
        return self._request("POST", "/payments", json_body=payload, headers=headers)

    @staticmethod
    def _check_sellers(errors: Dict[str, Any], sellers: Any, total: Optional[Decimal]) -> List[Dict[str, Any]]:
        if not isinstance(sellers, (list, tuple)) or not 1 <= len(sellers) <= MAX_SELLERS:
            errors["sellers"] = [f"sellers must be a list of 1 to {MAX_SELLERS} sellers."]
            return []
        shares: List[Dict[str, Any]] = []
        seen = set()
        subtotal = Decimal(0)
        for index, seller in enumerate(sellers):
            field = f"sellers.{index}"
            seller_id = seller.get("seller_id") if isinstance(seller, dict) else None
            if not isinstance(seller_id, str) or not seller_id or seller_id in seen:
                errors[field] = ["Each seller needs a seller_id, and can only appear once."]
                continue
            seen.add(seller_id)
            share = check_amount(errors, f"{field}.amount", seller.get("amount"))
            if share is not None:
                subtotal += share
                shares.append({"seller_id": seller_id, "amount": json_number(share)})
        if len(shares) == len(sellers) and total is not None and subtotal != total:
            errors["sellers"] = [f"The amounts of the sellers add up to {subtotal}, not to {total}."]
        return shares

    def get_payment(self, payment_id: str) -> Dict[str, Any]:
        """Read a split payment (`spo_...`). Its success status is `paid`."""
        return self._request("GET", f"/payments/{path_segment(payment_id, 'payment_id')}")

    def create_refund(
        self,
        payment_id: str,
        *,
        idempotency_key: str,
        amount: Optional[Number] = None,
        seller_id: Optional[str] = None,
        receiver: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Ask Tranzak to refund a split payment, while its shares are still pending.
        Without `amount`, refunds everything that can still be refunded (never the fee).

        `idempotency_key` is mandatory: after a timeout, retry with the SAME key to
        never refund twice. `seller_id` takes the money from one seller only; it is
        required for a partial refund of a payment with several sellers. `receiver`,
        the customer's mobile number, is required for NatCash. MonCash and NatCash
        amounts are whole gourdes.

        A live refund is not instant: wait for the `refund.succeeded`, `refund.failed`
        or `refund.canceled` webhook, or call `get_refund()`.
        """
        errors: Dict[str, Any] = {}
        check_text(errors, "payment_id", payment_id, 255, required=True)
        payload: Dict[str, Any] = {"payment_id": payment_id}
        if amount is not None:
            value = check_amount(errors, "amount", amount)
            if value is not None:
                payload["amount"] = json_number(value)
        if seller_id is not None:
            check_text(errors, "seller_id", seller_id, 255, required=True)
            payload["seller_id"] = seller_id
        if receiver is not None:
            payload["receiver"] = check_mobile(errors, "receiver", receiver)
        check_text(errors, "reason", reason, 500)
        raise_if(errors, "Invalid split refund request.")
        if reason is not None:
            payload["reason"] = reason
        headers = idempotency_headers(idempotency_key, required=True)
        return self._request("POST", "/refunds", json_body=payload, headers=headers)

    def get_refund(self, refund_id: str) -> Dict[str, Any]:
        """Read a refund (`rfd_...`): `pending`, `succeeded`, `failed` or `canceled`."""
        return self._request("GET", f"/refunds/{path_segment(refund_id, 'refund_id')}")
