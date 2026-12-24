"""
Check the SDK against the real Tranzak sandbox. No real money moves.

    TRANZAK_API_KEY=tk_test_... python examples/sandbox_check.py

It refuses to run with a live key, and never prints the key.
"""

import os
import sys
import uuid
from typing import Any, Callable

from tranzakht import TranzakClient, TranzakError, is_payment_confirmed

failures = 0


def step(name: str, action: Callable[[], Any]) -> Any:
    global failures
    try:
        result = action()
    except (TranzakError, AssertionError, KeyError, TypeError) as error:
        failures += 1
        code = getattr(error, "code", None)
        print(f"FAIL  {name}: {type(error).__name__} {code or ''} {error}")
        return None
    print(f"ok    {name}")
    return result


def main() -> int:
    client = TranzakClient(os.environ.get("TRANZAK_API_KEY") or "missing")
    if not client.is_test_mode:
        print("Set TRANZAK_API_KEY to a tk_test_ key. Live keys are refused here.")
        return 2

    reference = f"SDK-CHECK-{uuid.uuid4().hex[:12]}"
    order: dict[str, Any] = {
        "amount": 100, "currency": "HTG", "payment_method": "moncash", "customer_name": "SDK Check",
        "reference": reference, "idempotency_key": reference,
    }

    def replay(first: Any) -> None:
        again = client.create_checkout_session(**order)
        assert again["transaction_id"] == first["transaction_id"], "a second payment was created"

    def confirm(first: Any) -> None:
        client.verify_payment(first["transaction_id"])
        payment = client.get_payment(first["transaction_id"])
        assert is_payment_confirmed(payment, amount=100, currency="HTG", reference=reference), payment

    def refused() -> None:
        try:
            client.create_payment(1, "HTG", "moncash", "SDK Check")
        except TranzakError as error:
            assert error.status_code == 400, error
        else:
            raise AssertionError("the simulated failure was accepted")

    with client:
        step("health", client.health)
        step("payment methods", lambda: client.list_payment_methods()["data"])
        step("exchange rate", lambda: client.get_exchange_rate(500)["data"]["rate"])
        session = step("create checkout session (moncash)", lambda: client.create_checkout_session(**order))
        if session:
            step("same idempotency key, same payment", lambda: replay(session))
            step("verify then read the payment", lambda: confirm(session))
            step("read by reference", lambda: client.get_payment_by_reference(reference)["data"])
        natcash = (50, "HTG", "natcash", "SDK Check")
        step("create payment (natcash)", lambda: client.create_payment(*natcash)["payment_url"])
        step("create payment (card)", lambda: client.create_payment(500, "HTG", "card", "SDK Check")["client_secret"])
        step("simulated failure (amount 1)", refused)
        step("list payments", lambda: client.list_payments(per_page=5)["data"])
        step("sandbox events", lambda: client.list_events(limit=5)["data"])
        step("Tranzak Pay quote", lambda: client.tranzak_pay.get_quote(25, "USD")["data"])
    print(f"\n{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
