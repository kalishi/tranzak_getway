"""
Smallest example: create a MonCash payment. Use a tk_test_ key.

    pip install tranzakht
    export TRANZAK_API_KEY=tk_test_...
    python examples/quickstart.py
"""

import os
import uuid

from tranzakht import TranzakClient, TranzakError

api_key = os.getenv("TRANZAK_API_KEY")
if not api_key:
    raise SystemExit("Set TRANZAK_API_KEY before running this example.")

# In a real project, both come from your own order, saved in your database.
order_id = f"ORDER-{uuid.uuid4().hex[:12]}"
price = 100

with TranzakClient(api_key=api_key) as client:
    try:
        session = client.create_checkout_session(
            amount=price,
            currency="HTG",
            payment_method="moncash",
            customer_name="John Doe",
            reference=order_id,
            metadata={"product_name": "Iphone 13 Pro Max"},
            idempotency_key=f"{order_id}-attempt-1",
        )
        print("Save this id with the order:", session["transaction_id"])
        print("Then send the customer to:", session["payment_url"])
    except TranzakError as error:
        print(f"{type(error).__name__} ({error.code}): {error}")
