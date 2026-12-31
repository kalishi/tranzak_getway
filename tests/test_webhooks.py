import hashlib
import hmac
import unittest
from urllib.parse import urlencode

from tranzakht import SignatureVerificationError
from tranzakht.webhooks import (
    construct_event,
    is_payment_confirmed,
    parse_return_url,
    verify_return_url,
    verify_webhook_signature,
)


class TestWebhooks(unittest.TestCase):
    def setUp(self):
        self.webhook_secret = "my_super_secret_webhook_key"
        self.payload = b'{"event": "payment.completed", "transaction_id": "txn_abc123"}'
        self.valid_signature = hmac.new(
            self.webhook_secret.encode("utf-8"),
            self.payload,
            hashlib.sha256,
        ).hexdigest()

    def _sign(self, message):
        return hmac.new(self.webhook_secret.encode(), message.encode(), hashlib.sha256).hexdigest()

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

    def test_verify_return_url_rejects_legacy_signature(self):
        # "transaction_id:status" covers neither the amount nor the reference.
        legacy_sig = self._sign("txn_123:success")
        for query in (
            f"transaction_id=txn_123&status=success&signature={legacy_sig}",
            f"transaction_id=txn_123&status=success&reference=ORDER-999&signature={legacy_sig}",
            f"transaction_id=txn_123&transaction_id=txn_999&status=success&signature={legacy_sig}",
        ):
            self.assertFalse(verify_return_url(query, self.webhook_secret), query)

    def test_verify_return_url_invalid(self):
        invalid_query_string = "transaction_id=txn_123&status=success&signature=invalid_sig"
        self.assertFalse(verify_return_url(invalid_query_string, self.webhook_secret))

    def test_return_url_is_checked_on_the_raw_bytes(self):
        # Official example, plus encodings that parse_qs + urlencode would rewrite.
        signed = (
            "transaction_id=17843268616389&status=success&amount=500.00&currency=HTG"
            "&timestamp=1791122041&reference=ORDER%204821~a%2fb&empty="
        )
        query = f"{signed}&signature={self._sign(signed)}"
        for form in (query, "?" + query, query.encode()):
            self.assertTrue(verify_return_url(form, self.webhook_secret))
        params = parse_return_url(query, self.webhook_secret)
        self.assertEqual(params["reference"], "ORDER 4821~a/b")
        self.assertNotIn("signature", params)

    def test_only_the_last_signature_parameter_is_the_signature(self):
        # The return URL of the merchant may already have its own parameters.
        signed = "a=1&signature=mine&transaction_id=1"
        self.assertTrue(verify_return_url(f"{signed}&signature={self._sign(signed)}", self.webhook_secret))

    def test_return_url_rejects_tampering(self):
        signed = "transaction_id=1&status=failed&amount=500.00"
        signature = self._sign(signed)
        for query in (
            f"transaction_id=1&status=success&amount=500.00&signature={signature}",
            f"transaction_id=1&status=failed&amount=1.00&signature={signature}",
            f"{signed}&signature={signature}&status=success",
            f"status=success&{signed}&signature={signature}",
            f"transaction_id=1&signature={signature}&status=failed&amount=500.00",
            f"signature={signature}",
            signed,
        ):
            self.assertFalse(verify_return_url(query, self.webhook_secret), query)
            with self.assertRaises(SignatureVerificationError):
                parse_return_url(query, self.webhook_secret)

    def test_hostile_input_is_refused_without_crashing(self):
        for signature in (None, "", "\u00e9" * 64, "\ud800" * 64, "z" * 64, b"\xff" * 64, 12, "a" * 63):
            self.assertFalse(verify_webhook_signature(self.payload, signature, self.webhook_secret))
        for query in (None, "", b"a=\xff&signature=\xff", "a=1&signature=\u00e9", "\ud800&signature=ab", 5):
            self.assertFalse(verify_return_url(query, self.webhook_secret))
        for payload in (None, "\ud800", {"event": "x"}):
            self.assertFalse(verify_webhook_signature(payload, self.valid_signature, self.webhook_secret))

    def test_empty_secret_never_validates(self):
        signature = hmac.new(b"", self.payload, hashlib.sha256).hexdigest()
        for secret in ("", b"", None):
            self.assertFalse(verify_webhook_signature(self.payload, signature, secret))

    def test_construct_event(self):
        body = '{"event":"payment.success","timestamp":1,"data":{"transaction_id":"1"}}'
        for payload in (body, body.encode(), bytearray(body.encode())):
            event = construct_event(payload, self._sign(body), self.webhook_secret)
            self.assertEqual(event["data"]["transaction_id"], "1")
        with self.assertRaises(SignatureVerificationError):
            construct_event(body.replace('"1"', '"2"'), self._sign(body), self.webhook_secret)

    def test_construct_event_refuses_signed_text_that_is_not_an_event(self):
        # A customer can read this valid signature in their own return URL.
        for body in ("transaction_id=1&status=success", "[]", '"x"', '{"event":"a"}', '{"data":{}}', "null"):
            with self.assertRaises(SignatureVerificationError):
                construct_event(body, self._sign(body), self.webhook_secret)

    def test_is_payment_confirmed(self):
        data = {"status": "completed", "amount": "500.00", "currency": "HTG", "reference": "A"}
        expected = {"amount": 500, "currency": "HTG", "reference": "A"}
        self.assertTrue(is_payment_confirmed(data, **expected))
        self.assertTrue(is_payment_confirmed({"success": True, "data": data}, **expected))
        for change in (
            {"status": "processing"}, {"status": "refunded"}, {"amount": "5.00"}, {"amount": None},
            {"amount": "NaN"}, {"currency": "USD"}, {"reference": "B"}, {"reference": None},
        ):
            self.assertFalse(is_payment_confirmed({**data, **change}, **expected), change)
        # A payout webhook looks the same, but it is money that LEFT the account.
        self.assertFalse(is_payment_confirmed({**data, "payout_id": "PAY_1"}, **expected))
        for payment in (None, [], {}, {"data": None}):
            self.assertFalse(is_payment_confirmed(payment, **expected))


if __name__ == "__main__":
    unittest.main()
