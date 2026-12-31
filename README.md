# TranzakHT

A small Python SDK for the [Tranzak](https://docs.tranzak.co) payment gateway
(Haiti): MonCash, NatCash, Visa/Mastercard, QR code payments, marketplaces and
virtual cards, refunds and payouts. It is a plain interface over the API, with no business logic.

This is an unofficial package. It is not related to the Cameroonian company of the
same name (`tranzak.me`).

**Documentation**

- 🇫🇷 [Guide complet en français](https://github.com/kalishi/tranzak_getway/blob/main/docs/guide.fr.md) : de l'installation à la
  production, avec Django, Flask et FastAPI.
- [API reference](https://github.com/kalishi/tranzak_getway/blob/main/docs/reference.md): every method, argument and exception.
- [Smallest example](https://github.com/kalishi/tranzak_getway/blob/main/examples/quickstart.py): create one payment.
- [Example shop](https://github.com/kalishi/tranzak_getway/blob/main/examples/flask_shop.py): a complete Flask
  integration (payment, webhook, return page, reconciliation).
- [Changelog](https://github.com/kalishi/tranzak_getway/blob/main/CHANGELOG.md) · [Security](https://github.com/kalishi/tranzak_getway/blob/main/SECURITY.md)
- [Official Tranzak API documentation](https://docs.tranzak.co)

## Installation

```bash
pip install tranzakht
```

Python 3.10 or later. For local development: `pip install -e .`

## Configuration

Keep your keys in environment variables, on your server only:

```bash
TRANZAK_API_KEY=tk_test_your_api_key_here
TRANZAK_WEBHOOK_SECRET=your_webhook_secret_here
```

A `tk_test_` key uses the sandbox: no real money moves. You find both values in the
Tranzak dashboard, under **Developer**. Create one client and reuse it.

## Take a payment

```python
import os

from tranzakht import TranzakClient

client = TranzakClient(api_key=os.environ["TRANZAK_API_KEY"])

session = client.create_checkout_session(
    amount=1000,                      # 1000 HTG, not cents. int, float or Decimal
    currency="HTG",
    payment_method="moncash",         # "moncash", "natcash" or "card"
    customer_name="Jean Dupont",
    reference="ORDER-12345",          # unique per order
    idempotency_key="ORDER-12345-1",  # one per attempt: a retry never charges twice
)

# 1. Save session["transaction_id"], session["amount"] and session["currency"] with your order.
# 2. Redirect the customer to session["payment_url"].
```

Always compute the amount on your server. Read `amount` and `currency` from the
response: a USD price paid with MonCash or NatCash is converted and charged in HTG.

`create_payment()` takes the same fields and is needed for the card widget embedded
in your own page (`payment_method="card"` returns a `client_secret`). It has **no
idempotency**: after a network error, call `get_payment_by_reference()` before
creating again.

## Confirm a payment

The customer coming back to your site is never proof of payment. Use the signed
webhook, then read the payment. In this example, `find_payment` and `mark_as_paid_once`
are yours: they use what you saved when you created the payment. The
[example shop](https://github.com/kalishi/tranzak_getway/blob/main/examples/flask_shop.py) shows them in full.

```python
from flask import Flask, request
from tranzakht import SignatureVerificationError, construct_event, is_payment_confirmed

app = Flask(__name__)

@app.post("/webhooks/tranzak")
def tranzak_webhook():
    try:
        event = construct_event(
            request.get_data(),  # the raw body, not request.json
            request.headers.get("X-Tranzak-Signature"),
            os.environ["TRANZAK_WEBHOOK_SECRET"],
        )
    except SignatureVerificationError:
        return "", 403

    if event["event"] == "payment.success":
        saved = find_payment(event["data"]["transaction_id"])
        payment = client.get_payment(saved.transaction_id)
        if is_payment_confirmed(
            payment, amount=saved.amount, currency=saved.currency, reference=saved.reference
        ):
            mark_as_paid_once(saved)
    return "", 200
```

- **Process each event once.** Tranzak can deliver it several times: keep
  `(event, transaction_id)` under a unique constraint.
- **Do not refuse old timestamps**: retries keep the original one.
- **Use a separate website, with its own secret, for tests**, so that a test event can
  never reach your production orders.
- A card payment can go from `failed` to `completed`: `payment.success` wins.
- `payment.refunded` is sent when a card payment is fully refunded.
- An expired payment may send no webhook. Check pending orders on a timer with
  `get_payment()`, or `verify_payment()` to ask the provider again.

### Return URL

```python
from tranzakht import parse_return_url

params = parse_return_url(raw_query_string, os.environ["TRANZAK_WEBHOOK_SECRET"])
payment = client.get_payment(params["transaction_id"])
```

Pass the raw query string (`request.query_string` in Flask, `request.META["QUERY_STRING"]`
in Django). `status=failed` may only mean "not confirmed yet".

## Read payments

```python
client.get_payment("17843268616389")
client.get_payment_by_reference("ORDER-12345")
client.get_checkout_session("cs_...")

for payment in client.iter_payments(status="completed", from_date="2026-12-01"):
    print(payment["transaction_id"], payment["amount"])  # amounts are strings: use Decimal

client.list_payments(status="failed", per_page=50, page=2)  # one page, with "pagination"
client.verify_payment("17843268616389")  # ask MonCash or NatCash again
client.health()                 # the API answers and accepts your key
client.list_payment_methods()   # what your key can use now, with the limits
client.get_exchange_rate(500)   # HTG per USD, and the card minimum
client.list_events()            # sandbox only: test without a public webhook URL
```

`create_payment` and the checkout sessions return their fields at the root. The other
gateway methods return `{"success": True, "data": ...}`.

## Tranzak Pay (QR code)

```python
created = client.tranzak_pay.create_payment(
    25, "USD", reference="ORDER-12345", idempotency_key="ORDER-12345-qr"
)
created["data"]["qr"]["payload"]  # display it as a QR code

client.tranzak_pay.refund_payment(
    created["data"]["id"], amount=5, reason="Item returned", idempotency_key="ORDER-12345-refund-1"
)
```

Also: `get_payment`, `cancel_payment`, `get_quote`, `list_refunds`. The success status
is `paid`. After a failed refund call, retry with the **same** key.

## Split (marketplaces)

```python
session = client.split.create_connect_session("https://shop.example.com/sellers/back", external_ref="user_42")
# Send the seller to session["url"], then:
seller_id = client.split.get_connect_session(session["id"])["seller_id"]

payment = client.split.create_payment(
    1500, "HTG",
    sellers=[{"seller_id": seller_id, "amount": 1000}, {"seller_id": "sel_other", "amount": 500}],
    reference="ORDER-12345",
    idempotency_key="ORDER-12345",
)
# Redirect the customer to payment["checkout_url"].
```

Deliver on the `split.payment.completed` webhook, and only if
`event["environment"] == "live"`. Also: `get_payment`, `list_sellers`, `iter_sellers`,
`get_seller`.

Refund a split payment while its shares are still pending. `receiver` is required for NatCash:

```python
refund = client.split.create_refund(
    payment["id"], seller_id=seller_id, amount=500, idempotency_key="ORDER-12345-refund-1"
)
client.split.get_refund(refund["id"])["status"]  # pending, succeeded, failed or canceled
```

## Cards (virtual USD cards)

Tranzak must enable this service on your account. **There is no test mode: these calls
spend your real USD balance.**

```python
quote = client.cards.authorize_card("per_...", reference="CARD-1042")   # charges nothing
card = client.cards.create_card(quote["authorization"]["authorization_token"])  # charges
```

Also: `get_balance`, `create_person`, `update_person`, `request_card`, `list_cards`,
`get_card`, `list_transactions`, `freeze_card`, `unfreeze_card`, `revoke_card`,
`authorize_recharge`, `recharge_card`, `create_widget_session`, and more in the
[reference](https://github.com/kalishi/tranzak_getway/blob/main/docs/reference.md#clientcards). Before creating a widget
session, check that the logged-in user owns the card.

## Payouts (send money)

Send gourdes to a MonCash or NatCash account. You need an active Treasury account, a
funded payout wallet, and a live key authorized in the dashboard (**Payouts → Security**).
**There is no test mode: `send_payout` sends real money.**

```python
quote = client.payouts.authorize_payout(
    1000, "moncash", "50937000000", reference="PAYROLL-2026-10-001"
)["authorization"]                      # debits nothing; valid for 5 minutes
quote["total_debited"]                  # amount + fee

payout = client.payouts.send_payout(quote["authorization_token"])["payout"]  # sends the money
client.payouts.get_payout(payout["payout_id"])["payout"]["status"]
```

- After a `NetworkError`, send the **same token** again: the money leaves only once.
- `processing` and `pending` are not failures. Never create another payout meanwhile.
- The end is announced by the `payout.completed` or `payout.failed` webhook. A failed
  payout is returned to your wallet; try again with a new `reference`.

Also: `get_balance`, `get_payout_by_reference`, `list_payouts`.

## Which refund?

| Payment | Refund |
|---|---|
| Tranzak Pay (QR code) | `client.tranzak_pay.refund_payment` |
| Split | `client.split.create_refund` |
| Ordinary MonCash, NatCash or card payment | No refund route in the Tranzak API |

## Recurring payments (`lakaypay_card`)

`create_payment(..., payment_method="lakaypay_card", recurring=True,
recurring_interval="monthly")` creates a subscription, whose id is in
`metadata.subscription_id` of the first `payment.success` webhook. See
`get_subscription`, `list_subscriptions` and `cancel_subscription`. The API still
answers, but Tranzak no longer documents this: ask them before relying on it.

## Errors

Every exception inherits from `TranzakError` and has `code` (the stable API code),
`status_code`, `response` and `retry_after`.

| Exception | When |
|---|---|
| `ValidationError` | Refused locally, or by the API (422). See `errors` |
| `AuthenticationError` | Wrong key (401). Never retry in a loop: 10 attempts per hour |
| `PermissionDeniedError` | Not allowed for this key (403) |
| `NotFoundError`, `ConflictError` | 404, 409 |
| `RateLimitError` | 429: wait `retry_after` seconds |
| `ServerError` | 5xx, or an unreadable answer |
| `NetworkError` | No answer: **the payment may exist anyway** |
| `SignatureVerificationError` | Webhook or return URL that is not authentic |

Do not show these messages to your customers.

## Tests

```bash
pip install -e . flask
python -m unittest discover -s tests -t .
python docs/make_reference.py    # after changing a method or a docstring
```

To check the SDK against the real sandbox, with a `tk_test_` key:

```bash
python examples/sandbox_check.py
```

## License

[MIT](https://github.com/kalishi/tranzak_getway/blob/main/LICENSE)
