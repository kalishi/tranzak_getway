"""Local checks shared by every API family. Nothing here talks to the network."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional, Union
from urllib.parse import quote, urlsplit

from .exceptions import ValidationError

Number = Union[int, float, Decimal]

SUPPORTED_CURRENCIES = {"HTG", "USD"}
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}

_CENT = Decimal("0.01")
_FLOAT_NOISE = Decimal("0.000001")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9._:\-]+")
_MOBILE = re.compile(r"(?:509)?([0-9]{8})")


def one_of(values: Any) -> str:
    return f"must be one of: {', '.join(sorted(values))}."


def raise_if(errors: Dict[str, Any], message: str) -> None:
    if errors:
        raise ValidationError(message, errors=errors)


def to_decimal_amount(value: Any) -> Optional[Decimal]:
    """
    Return the amount as an exact 2-decimal value, or None if it is not a valid one.

    NaN, infinity, booleans and sub-cent amounts are refused. Binary noise of a
    float (59.969999999999995 for 19.99 * 3) is not a sub-cent amount: it is rounded.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    amount = Decimal(str(value))
    if not amount.is_finite():
        return None
    try:
        rounded = amount.quantize(_CENT)
    except InvalidOperation:
        return None
    tolerance = _FLOAT_NOISE if isinstance(value, float) else Decimal(0)
    return rounded if abs(amount - rounded) <= tolerance else None


def json_number(amount: Decimal) -> Union[int, float]:
    """`json` cannot encode Decimal. A 2-decimal value survives the float round trip."""
    return int(amount) if amount == amount.to_integral_value() else float(amount)


def check_amount(
    errors: Dict[str, Any], field: str, value: Any, minimum: Number = _CENT
) -> Optional[Decimal]:
    amount = to_decimal_amount(value)
    if amount is None or amount < Decimal(str(minimum)):
        errors[field] = [
            f"{field} must be a number in the real currency unit (not cents), "
            f"with at most 2 decimals, minimum {minimum}."
        ]
        return None
    return amount


def check_currency(errors: Dict[str, Any], currency: Any) -> None:
    if not isinstance(currency, str) or currency not in SUPPORTED_CURRENCIES:
        errors["currency"] = [f"currency {one_of(SUPPORTED_CURRENCIES)}"]


def check_text(
    errors: Dict[str, Any], field: str, value: Any, max_length: int, required: bool = False
) -> None:
    if value is None and not required:
        return
    if not isinstance(value, str) or (required and not value.strip()):
        errors[field] = [f"{field} must be a non-empty string." if required else f"{field} must be a string."]
    elif len(value) > max_length:
        errors[field] = [f"{field} must be at most {max_length} characters."]


def check_metadata(errors: Dict[str, Any], metadata: Any) -> None:
    if metadata is not None and not isinstance(metadata, dict):
        errors["metadata"] = ["metadata must be a dictionary."]


def check_integer(
    errors: Dict[str, Any], field: str, value: Any, minimum: int, maximum: Optional[int] = None
) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < minimum
        or (maximum is not None and value > maximum)
    ):
        limit = f"between {minimum} and {maximum}" if maximum is not None else f"of at least {minimum}"
        errors[field] = [f"{field} must be an integer {limit}."]


def check_choice(errors: Dict[str, Any], field: str, value: Any, choices: Any) -> None:
    if value is not None and (not isinstance(value, str) or value not in choices):
        errors[field] = [f"{field} {one_of(choices)}"]


def check_mobile(errors: Dict[str, Any], field: str, value: Any) -> Optional[str]:
    """Return a Haitian mobile number as 509XXXXXXXX. Money sent to a wrong one may be lost."""
    match = _MOBILE.fullmatch(re.sub(r"[ +\-]", "", value)) if isinstance(value, str) else None
    if match is None:
        errors[field] = [f"{field} must be a Haitian mobile number: 8 digits, with or without 509."]
        return None
    return f"509{match.group(1)}"


def date_param(errors: Dict[str, Any], field: str, value: Any) -> Optional[str]:
    if value is None:
        return None
    text = value.isoformat() if type(value) is date else value
    try:
        if not isinstance(text, str) or not _DATE.fullmatch(text):
            raise ValueError
        date.fromisoformat(text)
    except ValueError:
        errors[field] = [f"{field} must be a date or a 'YYYY-MM-DD' string."]
        return None
    return text


def idempotency_headers(
    key: Optional[str], min_length: int = 1, max_length: int = 255, required: bool = False
) -> Dict[str, str]:
    if key is None and not required:
        return {}
    if (
        not isinstance(key, str)
        or not min_length <= len(key) <= max_length
        or not _IDEMPOTENCY_KEY.fullmatch(key)
    ):
        raise ValidationError(
            "Invalid idempotency key.",
            errors={
                "idempotency_key": [
                    f"idempotency_key must be {min_length} to {max_length} characters among "
                    "letters, digits, '.', '_', ':' and '-'."
                ]
            },
        )
    return {"Idempotency-Key": key}


def path_segment(value: Any, field: str) -> str:
    """
    Encode a value as ONE path segment.

    "." and ".." are refused: percent-encoding does not protect them, and HTTP
    clients resolve them, which would send the request to another endpoint.
    """
    if not isinstance(value, str) or not value.strip() or value in {".", ".."}:
        raise ValidationError(
            "Invalid request path value.",
            errors={field: [f"{field} must be a non-empty identifier."]},
        )
    return quote(value, safe="")


def is_secure_url(url: Any) -> bool:
    """True for an https URL, or an http one that stays on this machine."""
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return False
    if not host or parts.username is not None or parts.password is not None:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and host in LOOPBACK_HOSTS)
