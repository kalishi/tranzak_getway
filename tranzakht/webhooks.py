import hashlib
import hmac
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional, Union
from urllib.parse import parse_qsl

from .exceptions import SignatureVerificationError

_HEX_SHA256 = re.compile(r"[0-9a-fA-F]{64}")
_SIGNATURE_MARKER = b"&signature="


def _to_bytes(value: Any) -> Optional[bytes]:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, str):
        return value.encode("utf-8", "surrogatepass")
    return None


def _signature_matches(message: bytes, signature: Any, secret: Any) -> bool:
    """Constant-time check that answers False, and never raises, on hostile input."""
    key = _to_bytes(secret)
    if isinstance(signature, bytes):
        signature = signature.decode("latin-1")
    if not key or not isinstance(signature, str):
        return False
    received = signature.strip()
    if received.startswith("sha256="):
        received = received[len("sha256="):]
    if not _HEX_SHA256.fullmatch(received):
        return False
    expected = hmac.new(key, message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, received.lower())


def verify_webhook_signature(
    payload: Union[str, bytes], signature: Optional[str], webhook_secret: str
) -> bool:
    """
    Verify the HMAC-SHA256 signature of a webhook notification.

    Pass the exact raw request body. In Flask, prefer request.get_data() over parsed JSON.
    Prefer `construct_event`, which also checks that the body really is an event.
    """
    body = _to_bytes(payload)
    return bool(body) and _signature_matches(body or b"", signature, webhook_secret)


def construct_event(
    payload: Union[str, bytes], signature: Optional[str], webhook_secret: str
) -> Dict[str, Any]:
    """
    Verify a webhook and return its event (`event`, `timestamp`, `data`...).

    Raises SignatureVerificationError if it is not authentic: answer HTTP 403.

    Tranzak signs return URLs with the same secret, and customers see those
    signatures. A signed query string is therefore refused here, as it is not an event.
    The same event can be delivered several times: process it once.
    """
    if not verify_webhook_signature(payload, signature, webhook_secret):
        raise SignatureVerificationError("Invalid webhook signature.")
    try:
        event = json.loads(_to_bytes(payload) or b"")
    except ValueError as exc:
        raise SignatureVerificationError("The webhook body is not a JSON event.") from exc
    if (
        not isinstance(event, dict)
        or not isinstance(event.get("event"), str)
        or not isinstance(event.get("data"), dict)
    ):
        raise SignatureVerificationError("The webhook body is not a Tranzak event.")
    return event


def _signed_part(query_string: Any, webhook_secret: Any) -> Optional[bytes]:
    query = _to_bytes(query_string)
    if not query:
        return None
    if query.startswith(b"?"):
        query = query[1:]
    signed, marker, received = query.rpartition(_SIGNATURE_MARKER)
    if not marker or not signed or not _signature_matches(signed, received, webhook_secret):
        return None
    return signed


def verify_return_url(query_string: Union[str, bytes], webhook_secret: str) -> bool:
    """
    Verify the HMAC-SHA256 signature from a Tranzak return URL.

    Pass the RAW query string, exactly as received: Tranzak signs those bytes, so
    a query string rebuilt from parsed parameters may not match. `signature` must
    be the last parameter.

    A valid signature only proves that the URL comes from Tranzak. It is not a
    proof of payment: call `get_payment()` before fulfilling anything.
    """
    return _signed_part(query_string, webhook_secret) is not None


def parse_return_url(query_string: Union[str, bytes], webhook_secret: str) -> Dict[str, str]:
    """
    Verify a return URL and return its signed parameters.

    Raises SignatureVerificationError if it is not authentic. `status="failed"` may
    only mean "not confirmed yet": always read the payment with `get_payment()`.
    """
    signed = _signed_part(query_string, webhook_secret)
    if signed is None:
        raise SignatureVerificationError("Invalid return URL signature.")
    return dict(parse_qsl(signed.decode("utf-8", "replace"), keep_blank_values=True))


def is_payment_confirmed(
    payment: Dict[str, Any], *, amount: Any, currency: str, reference: Optional[str] = None
) -> bool:
    """
    True only if the payment is completed AND is the one you expect.

    `payment` is the result of `get_payment()`, or the `data` of a verified event.
    `amount` and `currency` are what Tranzak said it would charge when you created
    the payment: a USD price paid with MonCash or NatCash is charged in HTG.

    A completed payout is always refused: it is money sent, not received.
    """
    data = payment.get("data", payment) if isinstance(payment, dict) else None
    if not isinstance(data, dict) or data.get("status") != "completed" or "payout_id" in data:
        return False
    try:
        same_amount = Decimal(str(data.get("amount"))) == Decimal(str(amount))
    except InvalidOperation:
        return False
    return (
        same_amount
        and data.get("currency") == currency
        and (reference is None or data.get("reference") == reference)
    )
