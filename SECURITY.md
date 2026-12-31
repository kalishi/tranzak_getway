# Security Policy

## Secrets

Do not commit API keys, webhook secrets, dashboard exports, `.env` files, or local credential files.

If a key or webhook secret is committed or shared accidentally, rotate it in the Tranzak dashboard immediately and update the local environment variable.

## Using this package safely

- Call it from your server only. Never ship an API key to a browser or a mobile app.
- A redirect or a `status=success` parameter is not proof of payment. Fulfil an order
  after a verified webhook AND `get_payment()`, checking amount, currency and reference.
- Process each webhook event once: signatures have no expiry, so a captured event can be replayed.
- Use separate websites, keys and webhook secrets for tests and production.
- Send an idempotency key whenever a method accepts one.
- Payouts send real money that you cannot call back. Authorize a separate key for them,
  never let a visitor choose the amount or the receiver without a check on your side, and
  read `get_payout_by_reference()` before you ever pay again.
- `TranzakError.response` can contain customer data: do not log it as is.

## Supported Versions

This project is pre-1.0. Security fixes should be applied to the latest `main` branch.

## Reporting

Open a private security advisory on GitHub if available. If not, contact the repository owner directly instead of opening a public issue with exploit details.
