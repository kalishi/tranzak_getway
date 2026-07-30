# TranzakHT

A small Python SDK for interacting with the Tranzak Payment Gateway API — a
plain interface over the API, meant to be reused as-is in any Python project
that needs to accept payments through Tranzak. It intentionally carries no
project-specific business logic.

## Features

- Create, list, retrieve, and verify payments — `moncash` (redirects to
  MonCash) and `lakaypay_card` (Tranzak-hosted card checkout, single payment
  or recurring subscription billing).
- Recurring subscriptions: create via a first `lakaypay_card` payment, then
  retrieve, list, or cancel them.
- Framework-agnostic webhook and return URL HMAC verification.
- Custom exceptions for authentication, validation, rate limit, not found, server, and network errors.
- Local validation for common request mistakes before sending API calls.

## Installation

For local development:

```bash
pip install -e .
```

## Configuration

Never hard-code live keys in source code. Use environment variables:

```bash
TRANZAK_API_KEY=tk_test_your_api_key_here
TRANZAK_WEBHOOK_SECRET=whsec_your_webhook_secret_here
TRANZAK_BASE_URL=https://tranzak.mykaypa.com/api/gateway/v1
```

This repository includes `.env.example`. Local secret files such as `.env` and `credential` are ignored by Git.

## Usage

```python
import os

from tranzakht import TranzakClient

client = TranzakClient(api_key=os.environ["TRANZAK_API_KEY"])

payment = client.create_payment(
    amount=1000,
    currency="HTG",
    payment_method="moncash",
    customer_name="Jean Dupont",
    customer_email="jean@example.com",
    customer_phone="+50937654321",
    description="Premium subscription",
    reference="ORDER_12345",
    metadata={"plan": "premium"},
)

print(payment["payment_url"])
```

## Retrieve Payments

```python
txn = client.get_payment("TXN_66234ABC7F891")
txn_by_ref = client.get_payment_by_reference("ORDER_12345")
payments = client.list_payments(status="completed", payment_method="lakaypay_card", per_page=20)
```

Note: the response of `create_payment` is **not** wrapped in a `data` key
(fields are at the root of the dict) — every other endpoint (`get_payment`,
`get_payment_by_reference`, `verify_payment`, `list_payments`,
`get_subscription`, `list_subscriptions`, `cancel_subscription`) returns
`{"success": True, "data": {...}}`.

## Card Payments and Recurring Subscriptions (`lakaypay_card`)

```python
payment = client.create_payment(
    amount=1000,
    currency="HTG",
    payment_method="lakaypay_card",
    customer_name="Jean Dupont",
    reference="PLAN-PRO-42",
    recurring=True,               # only supported for lakaypay_card
    recurring_interval="monthly", # daily | weekly | monthly | yearly
    recurring_interval_count=1,   # e.g. 2 + monthly = every 2 months
)
```

There is no endpoint to create a subscription directly — it is always born
from a first successful recurring-flagged `lakaypay_card` payment. Its
`subscription_id` (format `SUB_...`) is delivered in `metadata.subscription_id`
of the `payment.success` webhook for that first payment. Store it then — it's
your only way to retrieve it later.

```python
subscription = client.get_subscription("SUB_9C94F7654300A211")
active_subscriptions = client.list_subscriptions(status="active")
client.cancel_subscription("SUB_9C94F7654300A211")  # idempotent
```

## Verify Webhooks

Use the exact raw request body for signature verification.

```python
from flask import request, jsonify
from tranzakht import verify_webhook_signature

@app.route("/webhooks/tranzak", methods=["POST"])
def handle_webhook():
    signature = request.headers.get("X-Tranzak-Signature")
    payload = request.get_data()
    webhook_secret = os.environ["TRANZAK_WEBHOOK_SECRET"]

    if not verify_webhook_signature(payload, signature, webhook_secret):
        return jsonify({"error": "Invalid signature"}), 401

    data = request.json
    # Update your database only after validating the event and transaction details.
    return jsonify({"status": "success"}), 200
```

## Verify Return URLs

Return URL parameters are useful for redirect UX, but do not fulfill orders from URL data alone. Verify the signature, then call `get_payment()` and confirm the transaction status, amount, currency, and reference server-side.

```python
from tranzakht import verify_return_url

if verify_return_url(query_string, os.environ["TRANZAK_WEBHOOK_SECRET"]):
    # Then call client.get_payment(transaction_id) before trusting the result.
    print("Valid return URL")
else:
    print("Invalid signature")
```

## Running Tests

```bash
python -m unittest discover -s tranzakht/tests
```
