# Changelog

## 0.3.0

Aligned with the Tranzak documentation as of December 2026 (https://docs.tranzak.co).

### Security

- Redirects are no longer followed. `requests` forwarded the `X-Api-Key` header to
  whatever host a redirect pointed to.
- `base_url` must use https (http is only accepted for localhost).
- `verify_return_url` checks the raw query string, as Tranzak signs it. It used to
  rebuild it: genuine URLs containing `%20` or `~` were refused, and the signature
  was accepted anywhere in the URL.
- The old `transaction_id:status` return signature is no longer accepted. It covered
  neither the amount nor the reference, and a duplicated parameter could change the
  transaction it was thought to sign.
- A malformed signature returns `False`. It used to raise `TypeError` or
  `UnicodeDecodeError`, which anyone could trigger on a public webhook route.
- New `construct_event`: verifies a webhook and refuses signed text that is not an
  event, such as the signed return URL that every customer can read.
- `.` and `..` are refused as identifiers: they changed the called endpoint.
- NaN, infinite and sub-cent amounts are refused.
- An answer that is not JSON, or that says `"success": false`, is no longer returned
  as a success.
- `requests>=2.33.0`: older versions have known vulnerabilities (PYSEC-2026-1872,
  PYSEC-2026-1873, PYSEC-2026-2275). This version needs Python 3.10, so does the SDK now.

### Added

- `natcash` and `card` payment methods, `refunded` status.
- Hosted checkout: `create_checkout_session` (with `idempotency_key`), `get_checkout_session`.
- `list_payment_methods`, `get_exchange_rate`, `health`, `list_events`, `iter_events`,
  `iter_payments`, and a `page` argument on `list_payments`.
- `client.tranzak_pay`: QR code payments, quotes, cancellations and refunds.
- `client.split`: marketplace sellers, shared payments and their refunds.
- `client.cards`: virtual USD cards, persons, recharges and widget sessions.
- `client.payouts`: send gourdes to MonCash and NatCash accounts.
- `parse_return_url` and `is_payment_confirmed`.
- `PermissionDeniedError` (403), `ConflictError` (409), `SignatureVerificationError`;
  `code` and `retry_after` on every exception.
- Type hints are published (`py.typed`).
- MIT licence.
- Documentation: a complete guide in French, an API reference and an example shop.

### Fixed

- `Decimal` amounts crashed with `TypeError` when the request was really sent.
- HTTP 202 answers were raised as errors.

### Changed

- The default address is now `https://api.tranzak.co/api/gateway/v1`. The previous one
  still works: pass it as `base_url` to keep it.
- `customer_name` is checked locally, as the API requires it.
- `lakaypay_card`, `recurring` and the subscription methods are kept, but Tranzak no
  longer documents them.
- Tests are no longer installed with the package.

## 0.2.1

- Return URLs are verified in their original parameter order.

## 0.2.0

- `lakaypay_card`, recurring payments and subscriptions.
