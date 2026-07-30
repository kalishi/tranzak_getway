import hashlib
import hmac
from typing import Dict, List, Union
from urllib.parse import parse_qs, urlencode


def _to_bytes(value: Union[str, bytes]) -> bytes:
    if isinstance(value, bytes):
        return value
    return value.encode("utf-8")


def _normalize_signature(signature: str) -> str:
    return signature.removeprefix("sha256=").strip()


def verify_webhook_signature(payload: Union[str, bytes], signature: str, webhook_secret: str) -> bool:
    """
    Verify the HMAC-SHA256 signature of a webhook notification.

    Pass the exact raw request body. In Flask, prefer request.get_data() over parsed JSON.
    """
    if not payload or not signature or not webhook_secret:
        return False

    computed = hmac.new(
        webhook_secret.encode("utf-8"),
        _to_bytes(payload),
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(computed, _normalize_signature(signature))


def verify_return_url(query_string: Union[str, bytes], webhook_secret: str) -> bool:
    """
    Verify the HMAC-SHA256 signature from a Tranzak return URL.

    The preferred format signs the query string after removing the signature parameter.
    For compatibility, the older transaction_id:status format is accepted only when
    no additional parameters are present.
    """
    if not query_string or not webhook_secret:
        return False

    if isinstance(query_string, bytes):
        query_string = query_string.decode("utf-8")

    params: Dict[str, List[str]] = parse_qs(query_string, keep_blank_values=True)
    signature = params.pop("signature", [""])[0]
    if not signature:
        return False

    normalized_signature = _normalize_signature(signature)
    # Tranzak signs the query string in its original parameter order, not sorted.
    signed_query = urlencode(params, doseq=True)
    computed = hmac.new(
        webhook_secret.encode("utf-8"),
        signed_query.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if hmac.compare_digest(computed, normalized_signature):
        return True

    legacy_keys = {"transaction_id", "status"}
    if set(params) != legacy_keys:
        return False

    transaction_id = params.get("transaction_id", [""])[0]
    status = params.get("status", [""])[0]
    if not transaction_id or not status:
        return False

    legacy_data = f"{transaction_id}:{status}"
    legacy_computed = hmac.new(
        webhook_secret.encode("utf-8"),
        legacy_data.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(legacy_computed, normalized_signature)
