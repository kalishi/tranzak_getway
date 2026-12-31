# API reference

Generated from the code by `docs/make_reference.py`. Arguments without a default value are required.

## `client`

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

#### `client.close()`

Close the underlying HTTP connections.

#### `client.api_key`

The API key. Never log it.

#### `client.base_url`

The address of the gateway API.

#### `client.timeout`

The timeout of each request, in seconds.

#### `client.is_test_mode`

True when the key is a sandbox key: no real money moves.

#### `client.create_payment(amount, currency, payment_method, customer_name=None, customer_email=None, customer_phone=None, description=None, reference=None, metadata=None, recurring=None, recurring_interval=None, recurring_interval_count=None)`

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

#### `client.list_payments(status=None, payment_method=None, from_date=None, to_date=None, per_page=20, page=None)`

Retrieve a paginated list of payments, newest first.

`from_date`/`to_date` are dates or `YYYY-MM-DD` strings, filtered on `created_at`.
`per_page` is capped at 100 by the API.

#### `client.iter_payments(**filters)`

Iterate over every payment of every page. Same filters as `list_payments`.

#### `client.get_payment(transaction_id)`

Retrieve a payment by Tranzak transaction ID.

#### `client.get_payment_by_reference(reference)`

Retrieve a payment by your custom order reference.

Tranzak does not enforce unique references: use one per order.

#### `client.verify_payment(transaction_id)`

Force real-time verification of a payment status with the provider
(e.g. re-asks MonCash), rather than just reading the last known stored
status like `get_payment` does. Useful for reconciliation or when you
suspect a webhook was missed. Only trust `data.status`.

#### `client.create_checkout_session(amount, currency, payment_method, customer_name, customer_email=None, customer_phone=None, description=None, reference=None, metadata=None, platform=None, platform_version=None, idempotency_key=None)`

Create a payment with a hosted `payment_url` for every method, card included.

Send one `idempotency_key` per order attempt: retrying with the same key
after a timeout returns the same session and never charges twice.
The response is NOT wrapped in a `data` key.

#### `client.get_checkout_session(session_id)`

Retrieve a checkout session (`cs_...`). Does not contact the provider.

#### `client.list_payment_methods()`

List the methods your key can use right now, with their currencies and limits.

#### `client.get_exchange_rate(amount=None)`

Read the HTG per USD rate and the card minimum. `amount` is an optional HTG
amount to convert to USD.

#### `client.health()`

Check that the API is reachable and accepts your key.

#### `client.list_events(after=None, limit=50)`

Read finished TEST payments as webhook-like events, oldest first, to develop
without a public URL. Live keys raise PermissionDeniedError.

Keep `next_cursor` and pass it as `after` on the next call.

#### `client.iter_events(after=None, limit=100)`

Iterate over every sandbox event available now.

#### `client.get_subscription(subscription_id)`

Retrieve a recurring subscription (`SUB_...` id) created from a first
`lakaypay_card` payment with `recurring=True`.

#### `client.list_subscriptions(status=None, per_page=20)`

Retrieve a paginated list of subscriptions. Same shape as `list_payments`.

#### `client.cancel_subscription(subscription_id)`

Cancel a recurring subscription — stops future charges immediately.
Idempotent: calling this on an already-cancelled subscription returns
the same payload (HTTP 200) instead of raising.

## `client.tranzak_pay`

Card payments by QR code (Tranzak Pay app). Use it as `client.tranzak_pay`.

Every response is wrapped in `data`. `payment_id` is the `tzpay_...`
identifier or the `transaction_id`.

#### `client.tranzak_pay.create_payment(amount, currency, reference=None, description=None, metadata=None, customer_name=None, expires_in=None, idempotency_key=None)`

Create a payment, then display `data["qr"]["payload"]` as a QR code.

`expires_in` is in seconds, from 60 to 900 (300 by default).
`idempotency_key` (8 to 100 characters) makes a retry safe.

#### `client.tranzak_pay.get_payment(payment_id)`

Retrieve a payment. Its final success status is `paid`, not `completed`.

#### `client.tranzak_pay.cancel_payment(payment_id)`

Cancel a pending payment. Raises ConflictError if it is no longer pending.

#### `client.tranzak_pay.get_quote(amount, currency)`

Read the fee, the customer total and your net amount without creating a payment.

#### `client.tranzak_pay.refund_payment(payment_id, *, idempotency_key, amount=None, reason=None)`

Send money back to the customer's card. Without `amount`, refunds everything
that can still be refunded.

`idempotency_key` (8 to 100 characters) is mandatory: after a timeout or
`provider_unavailable`, retry with the SAME key to never refund twice.

#### `client.tranzak_pay.list_refunds(payment_id)`

List the refunds of a payment.

## `client.split`

Marketplaces: one payment shared between sellers. Use it as `client.split`.

Unlike the gateway, successful responses are NOT wrapped in `data`.

#### `client.split.create_connect_session(return_url, external_ref=None)`

Start connecting a seller: send their browser to the returned `url`.

`return_url` must be on the domain of your website. When the seller comes
back, read the session with `get_connect_session()`: the query string is
not proof of anything.

#### `client.split.get_connect_session(session_id)`

Read a connect session. `seller_id` is set once its status is `completed`.

#### `client.split.list_sellers(page=1)`

List your sellers, 100 per page, newest first.

#### `client.split.iter_sellers()`

Iterate over every seller of every page.

#### `client.split.get_seller(seller_id)`

Read one seller (`sel_...`).

#### `client.split.create_payment(amount, currency, sellers, reference=None, description=None, idempotency_key=None)`

Create a split payment, then send the customer to `checkout_url`.

`sellers` is a list of 1 to 20 `{"seller_id": "sel_...", "amount": 1000}`,
whose amounts add up to `amount`. Deliver only on the
`split.payment.completed` webhook, or when the status is `paid`.

#### `client.split.get_payment(payment_id)`

Read a split payment (`spo_...`). Its success status is `paid`.

#### `client.split.create_refund(payment_id, *, idempotency_key, amount=None, seller_id=None, receiver=None, reason=None)`

Ask Tranzak to refund a split payment, while its shares are still pending.
Without `amount`, refunds everything that can still be refunded (never the fee).

`idempotency_key` is mandatory: after a timeout, retry with the SAME key to
never refund twice. `seller_id` takes the money from one seller only; it is
required for a partial refund of a payment with several sellers. `receiver`,
the customer's mobile number, is required for NatCash. MonCash and NatCash
amounts are whole gourdes.

A live refund is not instant: wait for the `refund.succeeded`, `refund.failed`
or `refund.canceled` webhook, or call `get_refund()`.

#### `client.split.get_refund(refund_id)`

Read a refund (`rfd_...`): `pending`, `succeeded`, `failed` or `canceled`.

## `client.cards`

Virtual USD cards. Use it as `client.cards`.

There is NO test mode: this API only accepts live keys, and creating or
recharging a card spends your real USD balance. Card numbers are never
returned here, only shown by the Tranzak widget.

#### `client.cards.get_balance()`

Read your prepaid USD balance.

#### `client.cards.create_person(first_name, last_name, date_of_birth, email, phone, document_type, reference)`

Register the future owner of a card, then send them to `verification["url"]`.

`reference` is your own identifier for this person: sending the same one
again with the same details duplicates nothing.

#### `client.cards.list_persons()`

List the persons you registered.

#### `client.cards.get_person(person_id)`

Read a person and their `kyc_status`.

#### `client.cards.update_person(person_id, first_name=None, last_name=None, date_of_birth=None)`

Correct a person who is not verified yet. Returns a new verification link.

#### `client.cards.create_verification_link(person_id)`

Get a new verification link for a person who lost it, or whose check failed.

#### `client.cards.request_card(reference, initial_amount, first_name, last_name, date_of_birth, email, phone, document_type)`

Register a person and request their card in one call. CHARGES your USD
balance at once (fee + `initial_amount`, 5.00 to 2000.00 USD); refunded in
full if the identity check is refused or not completed.

`reference` is unique per card: sending it again never charges twice.

#### `client.cards.authorize_card(person_id, reference)`

Step 1 of a card creation: get the exact cost and a token valid for 5
minutes. Charges nothing. `reference` is unique per card.

#### `client.cards.create_card(authorization_token)`

Step 2: CHARGES your USD balance and creates the card. Sending the same token
again returns the same card.

#### `client.cards.list_cards(person_id=None, status=None, per_page=None)`

List your cards, newest first.

#### `client.cards.get_card(card_id)`

Read a card: status, last 4 digits and balance.

#### `client.cards.list_transactions(card_id)`

List purchases, refunds, holds and declined attempts of a card.

#### `client.cards.freeze_card(card_id)`

Freeze a card: every purchase is refused.

#### `client.cards.unfreeze_card(card_id)`

Unfreeze a card that you or its user froze.

#### `client.cards.revoke_card(card_id)`

Ask Tranzak to cancel a card FOR GOOD. It is frozen at once, and you cannot
unfreeze it while the request is open.

#### `client.cards.get_revocations(card_id)`

Read the state of the revocation requests of a card.

#### `client.cards.authorize_recharge(card_id, amount, reference)`

Step 1 of a recharge (10 USD at least): get the exact cost and a token valid
for 5 minutes. Charges nothing. `reference` is unique per recharge.

#### `client.cards.recharge_card(card_id, authorization_token)`

Step 2: CHARGES your USD balance and loads the card. Sending the same token
again returns the same recharge.

#### `client.cards.list_recharges(card_id)`

List the recharges of a card, newest first.

#### `client.cards.create_widget_session(card_id, origin=None, layout=None, native=False, permissions=None, style=None)`

Create a single-use session (5 minutes) to show a card to its owner.

CHECK FIRST that the logged-in user owns this card: the session lets its
holder see it. For a website, `origin` is one of your declared widget
domains; for a mobile app, pass `native=True` instead.

## `client.payouts`

Send gourdes to MonCash and NatCash accounts. Use it as `client.payouts`.

Needs an active Treasury account, a funded payout wallet, and a LIVE key that you
authorized for Payouts in the dashboard. There is no test mode.
Responses are not wrapped in `data`.

#### `client.payouts.get_balance()`

Read your Treasury and payout wallet balances, fees, minimums and daily limit.

#### `client.payouts.authorize_payout(amount, network, receiver, reference, description=None)`

Step 1: get the exact cost and a token valid for 5 minutes. Debits nothing.

`amount` is what the receiver gets, in HTG. `receiver` is a Haitian mobile
number of that `network` ("moncash" or "natcash"). `reference` (letters,
digits, ".", "_", "-") can be used only once, even if the payout fails: use
one per business operation, so that nobody is paid twice.

#### `client.payouts.send_payout(authorization_token)`

Step 2: DEBITS your payout wallet (amount + fee) and sends the money.

After a timeout, send the SAME token again: you get the same payout, with
`duplicate` set to True. The result is not final yet: wait for the
`payout.completed` or `payout.failed` webhook, or call `get_payout()`.

#### `client.payouts.get_payout(payout_id)`

Read a payout (`PAY_...`). While it is `processing` or `pending`, never create
another one for the same operation. If it is `failed`, the amount and the fee
go back to your wallet: see `failure_code` and `retryable`.

#### `client.payouts.get_payout_by_reference(reference)`

Read a payout by your own reference, for example after a network error.

#### `client.payouts.list_payouts(status=None, per_page=None)`

List your payouts, up to 100 per page.

## Functions

Import them from `tranzakht`.

#### `construct_event(payload, signature, webhook_secret)`

Verify a webhook and return its event (`event`, `timestamp`, `data`...).

Raises SignatureVerificationError if it is not authentic: answer HTTP 403.

Tranzak signs return URLs with the same secret, and customers see those
signatures. A signed query string is therefore refused here, as it is not an event.
The same event can be delivered several times: process it once.

#### `verify_webhook_signature(payload, signature, webhook_secret)`

Verify the HMAC-SHA256 signature of a webhook notification.

Pass the exact raw request body. In Flask, prefer request.get_data() over parsed JSON.
Prefer `construct_event`, which also checks that the body really is an event.

#### `parse_return_url(query_string, webhook_secret)`

Verify a return URL and return its signed parameters.

Raises SignatureVerificationError if it is not authentic. `status="failed"` may
only mean "not confirmed yet": always read the payment with `get_payment()`.

#### `verify_return_url(query_string, webhook_secret)`

Verify the HMAC-SHA256 signature from a Tranzak return URL.

Pass the RAW query string, exactly as received: Tranzak signs those bytes, so
a query string rebuilt from parsed parameters may not match. `signature` must
be the last parameter.

A valid signature only proves that the URL comes from Tranzak. It is not a
proof of payment: call `get_payment()` before fulfilling anything.

#### `is_payment_confirmed(payment, *, amount, currency, reference=None)`

True only if the payment is completed AND is the one you expect.

`payment` is the result of `get_payment()`, or the `data` of a verified event.
`amount` and `currency` are what Tranzak said it would charge when you created
the payment: a USD price paid with MonCash or NatCash is charged in HTG.

A completed payout is always refused: it is money sent, not received.

## Exceptions

#### `TranzakError`

Base exception class for all Tranzak related errors.

Attributes:
    message: Human-readable error message (meant for you, not for your customers).
    response: The raw JSON response from the API, if available.
    status_code: The HTTP status code of the response, if there was one.
    code: The stable error code of the API (its `error` field), e.g.
        "amount_too_low" or "idempotency_key_reused". Branch on this one.
    retry_after: Seconds to wait before retrying, when the API gave a delay.

#### `ValidationError`

Raised when the request data is invalid: refused locally, or by the API (HTTP 422).

Attributes:
    errors: A dictionary containing specific field errors.

#### `AuthenticationError`

Raised when the API key is invalid or missing (HTTP 401). Do not retry in a loop.

#### `PermissionDeniedError`

Raised when the key is valid but the action is not allowed (HTTP 403), e.g.
`payment_method_not_approved`, `events_test_only`, `split_not_enabled`.

#### `NotFoundError`

Raised when the requested resource is not found (HTTP 404).

#### `ConflictError`

Raised when the request conflicts with the current state (HTTP 409), e.g.
`idempotency_in_progress`, `payment_not_cancelable`, `reference_conflict`.

#### `RateLimitError`

Raised when the API rate limit is exceeded (HTTP 429). See `retry_after`.

#### `ServerError`

Raised when the Tranzak API encounters an internal server error (HTTP 500+).

#### `NetworkError`

Raised when no Tranzak API response was received (timeout, DNS, TLS...).

The outcome of a write is then UNKNOWN: it may have reached Tranzak. Retry
with the same idempotency key, or look the payment up by reference first.

#### `SignatureVerificationError`

Raised when a webhook or a return URL is not authentic. Answer HTTP 403 and
ignore its content.
