import hashlib
import hmac
import unittest
from urllib.parse import urlencode

from tranzakht.webhooks import verify_return_url, verify_webhook_signature


class TestWebhooks(unittest.TestCase):
    def setUp(self):
        self.webhook_secret = "my_super_secret_webhook_key"
        self.payload = b'{"event": "payment.completed", "transaction_id": "txn_abc123"}'
        self.valid_signature = hmac.new(
            self.webhook_secret.encode("utf-8"),
            self.payload,
            hashlib.sha256,
        ).hexdigest()

    def test_verify_webhook_signature_valid(self):
        self.assertTrue(verify_webhook_signature(self.payload, self.valid_signature, self.webhook_secret))

    def test_verify_webhook_signature_valid_with_prefix(self):
        self.assertTrue(verify_webhook_signature(self.payload, f"sha256={self.valid_signature}", self.webhook_secret))

    def test_verify_webhook_signature_invalid(self):
        self.assertFalse(verify_webhook_signature(self.payload, "invalid_sig", self.webhook_secret))

    def test_verify_webhook_signature_empty(self):
        self.assertFalse(verify_webhook_signature("", self.valid_signature, self.webhook_secret))

    def test_verify_return_url_valid_full_query_signature(self):
        # Tranzak signs the query string in its original parameter order, not sorted.
        ordered_params = [
            ("transaction_id", "txn_123"),
            ("status", "success"),
            ("reference", "ORDER-123"),
        ]
        signed_query = urlencode(ordered_params, doseq=True)
        valid_return_sig = hmac.new(
            self.webhook_secret.encode("utf-8"),
            signed_query.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        valid_query_string = f"transaction_id=txn_123&status=success&reference=ORDER-123&signature={valid_return_sig}"
        self.assertTrue(verify_return_url(valid_query_string, self.webhook_secret))

    def test_verify_return_url_legacy_valid_without_extra_params(self):
        data = "txn_123:success"
        valid_return_sig = hmac.new(
            self.webhook_secret.encode("utf-8"),
            data.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        valid_query_string = f"transaction_id=txn_123&status=success&signature={valid_return_sig}"
        self.assertTrue(verify_return_url(valid_query_string, self.webhook_secret))

    def test_verify_return_url_rejects_legacy_signature_when_reference_is_present(self):
        data = "txn_123:success"
        legacy_sig = hmac.new(
            self.webhook_secret.encode("utf-8"),
            data.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        tampered_query_string = f"transaction_id=txn_123&status=success&reference=ORDER-999&signature={legacy_sig}"
        self.assertFalse(verify_return_url(tampered_query_string, self.webhook_secret))

    def test_verify_return_url_invalid(self):
        invalid_query_string = "transaction_id=txn_123&status=success&signature=invalid_sig"
        self.assertFalse(verify_return_url(invalid_query_string, self.webhook_secret))


if __name__ == "__main__":
    unittest.main()
