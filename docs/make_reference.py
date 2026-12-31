"""Write docs/reference.md from the docstrings: python docs/make_reference.py"""

import inspect
import pathlib

import tranzakht
from tranzakht.cards import Cards
from tranzakht.payouts import Payouts
from tranzakht.split import Split
from tranzakht.tranzak_pay import TranzakPay

OUTPUT = pathlib.Path(__file__).with_name("reference.md")
CLASSES = [
    ("client", tranzakht.TranzakClient),
    ("client.tranzak_pay", TranzakPay),
    ("client.split", Split),
    ("client.cards", Cards),
    ("client.payouts", Payouts),
]
FUNCTIONS = ["construct_event", "verify_webhook_signature", "parse_return_url", "verify_return_url",
             "is_payment_confirmed"]
EXCEPTIONS = ["TranzakError", "ValidationError", "AuthenticationError", "PermissionDeniedError", "NotFoundError",
              "ConflictError", "RateLimitError", "ServerError", "NetworkError", "SignatureVerificationError"]


def signature(name, function):
    """The call as a user writes it: no `self`, no types."""
    parts, keyword_only = [], False
    for parameter in inspect.signature(function).parameters.values():
        if parameter.name == "self":
            continue
        if parameter.kind is parameter.KEYWORD_ONLY and not keyword_only:
            keyword_only = True
            parts.append("*")
        text = f"**{parameter.name}" if parameter.kind is parameter.VAR_KEYWORD else parameter.name
        parts.append(text if parameter.default is parameter.empty else f"{text}={parameter.default!r}")
    return f"{name}({', '.join(parts)})"


def entry(title, item):
    return [f"#### `{title}`", "", inspect.getdoc(item) or "", ""]


def render():
    lines = ["# API reference", "", "Generated from the code by `docs/make_reference.py`. Arguments without a "
             "default value are required.", ""]
    for access, cls in CLASSES:
        lines += [f"## `{access}`", "", inspect.getdoc(cls) or "", ""]
        for name, item in vars(cls).items():
            if name.startswith("_"):
                continue
            if isinstance(item, property):
                lines += entry(f"{access}.{name}", item.fget)
            else:
                lines += entry(signature(f"{access}.{name}", item), item)
    lines += ["## Functions", "", "Import them from `tranzakht`.", ""]
    for name in FUNCTIONS:
        lines += entry(signature(name, getattr(tranzakht, name)), getattr(tranzakht, name))
    lines += ["## Exceptions", ""]
    for name in EXCEPTIONS:
        lines += entry(name, getattr(tranzakht, name))
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    OUTPUT.write_text(render(), encoding="utf-8", newline="\n")
