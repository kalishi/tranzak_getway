# Goal Description

The objective is to create a well-structured Python package that acts as a wrapper for the Tranzak Payment Gateway API. This package will provide a simple, pythonic interface allowing developers to authenticate, create payments, retrieve transaction details, verify webhook signatures, and handle specific API errors using custom exceptions.

## User Review Required

- **Package Name**: Let me know if you have a specific name in mind for the Python package (e.g., `tranzak`, `tranzak-python`, `tranzak-gateway`).
- **Framework Support**: The webhook and redirect URL verification functions will be framework-agnostic. Let me know if you want built-in support (decorators/mixins) for specific frameworks like Django or Flask, or if pure Python functions are sufficient.

## Proposed Changes

### 1. Package Structure

The package will be organized as follows:

```text
tranzak/
├── __init__.py          # Exposes the main Client and specific Classes
├── client.py            # Main TranzakClient class
├── exceptions.py        # Custom error classes (TranzakError, ValidationError, etc.)
├── models.py            # Optional data classes for structured request/response
├── webhooks.py          # Utilities for verifying HMAC signatures for webhooks and redirects
└── tests/
    ├── __init__.py
    ├── test_client.py
    ├── test_webhooks.py
    └── test_exceptions.py
```

### 2. Custom Exceptions (`exceptions.py`)

A hierarchy of exceptions will be implemented to handle all error types defined by the API:
- `TranzakError` (Base class for all errors)
- `AuthenticationError` (401 Unauthorized)
- `ValidationError` (422 Validation Error, containing specific field errors)
- `RateLimitError` (429 Rate Limit Exceeded)
- `NotFoundError` (404 Not Found)
- `ServerError` (500 Internal Server Error)

### 3. TranzakClient Class (`client.py`)

The primary entry point for users.
**Initialization**:
```python
client = TranzakClient(api_key="your_api_key_here")
```

**Methods**:
- `create_payment(amount, currency, payment_method, **kwargs)`: Creates a payment.
- `list_payments(status=None, limit=20, **kwargs)`: Fetches a paginated list of payments.
- `get_payment(transaction_id)`: Retrieves a specific payment by its ID.
- `get_payment_by_reference(reference)`: Retrieves a payment using the developer's custom order reference.
- `verify_payment(transaction_id)`: Forces real-time verification of a payment status with the provider.

### 4. Webhooks & Events (`webhooks.py`)

Utility functions to help the user verify signatures.
- `verify_webhook_signature(payload_body, signature, webhook_secret)`
- `verify_return_url(url_params_dict, webhook_secret)`

### 5. Interaction Example

Here is how a user will interact with the package:
```python
from tranzak import TranzakClient
from tranzak.exceptions import ValidationError

client = TranzakClient(api_key="tk_live_...")

try:
    payment = client.create_payment(
        amount=1000, 
        currency="HTG", 
        payment_method="moncash",
        reference="ORDER_123"
    )
    print(payment['payment_url'])
except ValidationError as e:
    print(f"Validation failed: {e.errors}")
```

## Verification Plan

### Automated Tests
- Use `pytest` for unit testing.
- Use `responses` or `requests-mock` to mock API responses and verify HTTP requests without hitting the actual Tranzak API.
- Test scenarios:
  - Successful payment creation.
  - Exception raising for 401, 404, 422 (validating the content of `e.errors`), and 429.
  - Proper formatting of `X-API-Key` headers.
  - Successful and failed webhook signature verification.

### Manual Verification
- Review the code structure and type hints for IDE autocompletion.
- Provide a `README.md` containing usage examples so a developer can immediately start using it.
