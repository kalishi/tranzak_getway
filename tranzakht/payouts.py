import re
from typing import Any, Dict, Optional

from ._http import Resource
from ._validation import (
    Number,
    check_amount,
    check_choice,
    check_integer,
    check_mobile,
    check_text,
    json_number,
    one_of,
    path_segment,
    raise_if,
)

PAYOUT_NETWORKS = {"moncash", "natcash"}
PAYOUT_STATUSES = {"processing", "pending", "completed", "failed"}

_REFERENCE = re.compile(r"[A-Za-z0-9._\-]{1,100}")


class Payouts(Resource):
    """
    Send gourdes to MonCash and NatCash accounts. Use it as `client.payouts`.

    Needs an active Treasury account, a funded payout wallet, and a LIVE key that you
    authorized for Payouts in the dashboard. There is no test mode.
    Responses are not wrapped in `data`.
    """

    def get_balance(self) -> Dict[str, Any]:
        """Read your Treasury and payout wallet balances, fees, minimums and daily limit."""
        return self._request("GET", "/balance")

    def authorize_payout(
        self,
        amount: Number,
        network: str,
        receiver: str,
        reference: str,
        description: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Step 1: get the exact cost and a token valid for 5 minutes. Debits nothing.

        `amount` is what the receiver gets, in HTG. `receiver` is a Haitian mobile
        number of that `network` ("moncash" or "natcash"). `reference` (letters,
        digits, ".", "_", "-") can be used only once, even if the payout fails: use
        one per business operation, so that nobody is paid twice.
        """
        errors: Dict[str, Any] = {}
        value = check_amount(errors, "amount", amount)
        if not isinstance(network, str) or network not in PAYOUT_NETWORKS:
            errors["network"] = [f"network {one_of(PAYOUT_NETWORKS)}"]
        number = check_mobile(errors, "receiver", receiver)
        if not isinstance(reference, str) or not _REFERENCE.fullmatch(reference):
            errors["reference"] = [
                "reference must be 1 to 100 characters among letters, digits, '.', '_' and '-'."
            ]
        check_text(errors, "description", description, 100)
        raise_if(errors, "Invalid payout request.")
        assert value is not None

        payload: Dict[str, Any] = {
            "amount": json_number(value),
            "network": network,
            "receiver": number,
            "reference": reference,
        }
        if description is not None:
            payload["description"] = description
        return self._request("POST", "/payouts/authorize", json_body=payload)

    def send_payout(self, authorization_token: str) -> Dict[str, Any]:
        """
        Step 2: DEBITS your payout wallet (amount + fee) and sends the money.

        After a timeout, send the SAME token again: you get the same payout, with
        `duplicate` set to True. The result is not final yet: wait for the
        `payout.completed` or `payout.failed` webhook, or call `get_payout()`.
        """
        errors: Dict[str, Any] = {}
        check_text(errors, "authorization_token", authorization_token, 4096, required=True)
        raise_if(errors, "Invalid authorization token.")
        return self._request("POST", "/payouts", json_body={"authorization_token": authorization_token})

    def get_payout(self, payout_id: str) -> Dict[str, Any]:
        """
        Read a payout (`PAY_...`). While it is `processing` or `pending`, never create
        another one for the same operation. If it is `failed`, the amount and the fee
        go back to your wallet: see `failure_code` and `retryable`.
        """
        return self._request("GET", f"/payouts/{path_segment(payout_id, 'payout_id')}")

    def get_payout_by_reference(self, reference: str) -> Dict[str, Any]:
        """Read a payout by your own reference, for example after a network error."""
        return self._request("GET", f"/payouts/reference/{path_segment(reference, 'reference')}")

    def list_payouts(self, status: Optional[str] = None, per_page: Optional[int] = None) -> Dict[str, Any]:
        """List your payouts, up to 100 per page."""
        errors: Dict[str, Any] = {}
        check_choice(errors, "status", status, PAYOUT_STATUSES)
        if per_page is not None:
            check_integer(errors, "per_page", per_page, 1, 100)
        raise_if(errors, "Invalid payout list request.")
        params = {"status": status, "per_page": per_page}
        return self._request("GET", "/payouts", params={k: v for k, v in params.items() if v is not None})
