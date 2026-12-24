from typing import Any, Dict, Optional

from ._http import Resource
from ._validation import (
    Number,
    check_amount,
    check_currency,
    check_integer,
    check_metadata,
    check_text,
    idempotency_headers,
    json_number,
    path_segment,
    raise_if,
)


class TranzakPay(Resource):
    """
    Card payments by QR code (Tranzak Pay app). Use it as `client.tranzak_pay`.

    Every response is wrapped in `data`. `payment_id` is the `tzpay_...`
    identifier or the `transaction_id`.
    """

    def create_payment(
        self,
        amount: Number,
        currency: str,
        reference: Optional[str] = None,
        description: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        customer_name: Optional[str] = None,
        expires_in: Optional[int] = None,
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create a payment, then display `data["qr"]["payload"]` as a QR code.

        `expires_in` is in seconds, from 60 to 900 (300 by default).
        `idempotency_key` (8 to 100 characters) makes a retry safe.
        """
        errors: Dict[str, Any] = {}
        value = check_amount(errors, "amount", amount)
        check_currency(errors, currency)
        check_text(errors, "reference", reference, 255)
        check_text(errors, "description", description, 500)
        check_text(errors, "customer_name", customer_name, 255)
        check_metadata(errors, metadata)
        if expires_in is not None:
            check_integer(errors, "expires_in", expires_in, 60, 900)
        raise_if(errors, "Invalid Tranzak Pay request.")
        assert value is not None

        payload: Dict[str, Any] = {"amount": json_number(value), "currency": currency}
        optional = {
            "reference": reference,
            "description": description,
            "metadata": metadata,
            "customer_name": customer_name,
            "expires_in": expires_in,
        }
        payload.update({key: item for key, item in optional.items() if item is not None})
        headers = idempotency_headers(idempotency_key, 8, 100)
        return self._request("POST", "/payments", json_body=payload, headers=headers)

    def get_payment(self, payment_id: str) -> Dict[str, Any]:
        """Retrieve a payment. Its final success status is `paid`, not `completed`."""
        return self._request("GET", f"/payments/{path_segment(payment_id, 'payment_id')}")

    def cancel_payment(self, payment_id: str) -> Dict[str, Any]:
        """Cancel a pending payment. Raises ConflictError if it is no longer pending."""
        return self._request("POST", f"/payments/{path_segment(payment_id, 'payment_id')}/cancel")

    def get_quote(self, amount: Number, currency: str) -> Dict[str, Any]:
        """Read the fee, the customer total and your net amount without creating a payment."""
        errors: Dict[str, Any] = {}
        value = check_amount(errors, "amount", amount)
        check_currency(errors, currency)
        raise_if(errors, "Invalid Tranzak Pay quote request.")
        assert value is not None
        return self._request("GET", "/quote", params={"amount": json_number(value), "currency": currency})

    def refund_payment(
        self,
        payment_id: str,
        *,
        idempotency_key: str,
        amount: Optional[Number] = None,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Send money back to the customer's card. Without `amount`, refunds everything
        that can still be refunded.

        `idempotency_key` (8 to 100 characters) is mandatory: after a timeout or
        `provider_unavailable`, retry with the SAME key to never refund twice.
        """
        errors: Dict[str, Any] = {}
        payload: Dict[str, Any] = {}
        if amount is not None:
            value = check_amount(errors, "amount", amount)
            if value is not None:
                payload["amount"] = json_number(value)
        check_text(errors, "reason", reason, 255)
        raise_if(errors, "Invalid refund request.")
        if reason is not None:
            payload["reason"] = reason
        headers = idempotency_headers(idempotency_key, 8, 100, required=True)
        segment = path_segment(payment_id, "payment_id")
        return self._request("POST", f"/payments/{segment}/refund", json_body=payload, headers=headers)

    def list_refunds(self, payment_id: str) -> Dict[str, Any]:
        """List the refunds of a payment."""
        return self._request("GET", f"/payments/{path_segment(payment_id, 'payment_id')}/refunds")
