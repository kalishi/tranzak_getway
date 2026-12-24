import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

import requests

from tranzakht.client import TranzakClient
from tranzakht.exceptions import (
    AuthenticationError,
    NetworkError,
    NotFoundError,
    RateLimitError,
    ServerError,
    ValidationError,
)


class TestTranzakClient(unittest.TestCase):
    def setUp(self):
        self.api_key = "test_api_key"
        self.client = TranzakClient(api_key=self.api_key)

    def _mock_response(self, status_code, json_data):
        mock_resp = MagicMock()
        mock_resp.status_code = status_code
        mock_resp.json.return_value = json_data
        return mock_resp

    @patch("requests.Session.request")
    def test_create_payment_success(self, mock_request):
        mock_request.return_value = self._mock_response(
            201,
            {
                "success": True,
                "transaction_id": "txn_123",
                "payment_url": "https://example.com/pay",
            },
        )

        response = self.client.create_payment(
            amount=1000,
            currency="HTG",
            payment_method="moncash",
            customer_name="John Doe",
            metadata={"order_id": "123"},
        )

        self.assertTrue(response["success"])
        self.assertEqual(response["transaction_id"], "txn_123")

        args, kwargs = mock_request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "https://api.tranzak.co/api/gateway/v1/payments")
        self.assertEqual(kwargs["json"]["amount"], 1000)
        self.assertEqual(kwargs["json"]["customer_name"], "John Doe")
        self.assertEqual(kwargs["json"]["metadata"]["order_id"], "123")

    @patch("requests.Session.request")
    def test_create_payment_authentication_error(self, mock_request):
        mock_request.return_value = self._mock_response(
            401,
            {
                "success": False,
                "error": "Invalid API key",
                "message": "The provided API key is not valid",
            },
        )

        with self.assertRaises(AuthenticationError) as context:
            self.client.create_payment(1000, "HTG", "moncash", "Jean Dupont")

        self.assertEqual(context.exception.status_code, 401)
        self.assertIn("provided API key is not valid", context.exception.message)

    def test_create_payment_local_validation_error(self):
        with self.assertRaises(ValidationError) as context:
            self.client.create_payment(amount=None, currency="HTG", payment_method="moncash")

        self.assertEqual(context.exception.status_code, 422)
        self.assertIn("amount", context.exception.errors)

    def test_create_payment_rejects_unsupported_payment_method(self):
        with self.assertRaises(ValidationError) as context:
            self.client.create_payment(amount=1000, currency="HTG", payment_method="crypto")

        self.assertIn("payment_method", context.exception.errors)

    @patch("requests.Session.request")
    def test_create_payment_accepts_lakaypay_card(self, mock_request):
        mock_request.return_value = self._mock_response(
            201,
            {
                "success": True,
                "transaction_id": "txn_456",
                "payment_url": "https://tranzak.mykaypa.com/checkout/card/abc",
                "checkout_token": "abc",
            },
        )

        response = self.client.create_payment(
            amount=250,
            currency="HTG",
            payment_method="lakaypay_card",
            customer_name="Jean Dupont",
        )

        self.assertTrue(response["success"])
        args, kwargs = mock_request.call_args
        self.assertEqual(kwargs["json"]["payment_method"], "lakaypay_card")

    @patch("requests.Session.request")
    def test_create_payment_accepts_decimal_amount(self, mock_request):
        # The API expects the real currency unit (not cents) — decimals like
        # 132.50 HTG must be accepted, not just whole integers.
        mock_request.return_value = self._mock_response(
            201, {"success": True, "transaction_id": "txn_789", "payment_url": "https://example.com/pay"}
        )

        self.client.create_payment(
            amount=Decimal("132.50"), currency="HTG", payment_method="moncash", customer_name="Jean Dupont"
        )

        args, kwargs = mock_request.call_args
        # As a JSON number: json cannot encode Decimal.
        self.assertEqual(repr(kwargs["json"]["amount"]), "132.5")

    def test_create_payment_rejects_amount_below_minimum(self):
        with self.assertRaises(ValidationError) as context:
            self.client.create_payment(amount=0.5, currency="HTG", payment_method="moncash")

        self.assertIn("amount", context.exception.errors)

    @patch("requests.Session.request")
    def test_create_payment_recurring_lakaypay_card(self, mock_request):
        mock_request.return_value = self._mock_response(
            201, {"success": True, "transaction_id": "txn_sub_1", "payment_url": "https://example.com/pay"}
        )

        self.client.create_payment(
            amount=1000,
            currency="HTG",
            payment_method="lakaypay_card",
            customer_name="Jean Dupont",
            recurring=True,
            recurring_interval="monthly",
        )

        args, kwargs = mock_request.call_args
        self.assertTrue(kwargs["json"]["recurring"])
        self.assertEqual(kwargs["json"]["recurring_interval"], "monthly")
        self.assertEqual(kwargs["json"]["recurring_interval_count"], 1)

    def test_create_payment_recurring_rejects_non_lakaypay_card(self):
        with self.assertRaises(ValidationError) as context:
            self.client.create_payment(
                amount=1000,
                currency="HTG",
                payment_method="moncash",
                recurring=True,
                recurring_interval="monthly",
            )

        self.assertIn("recurring", context.exception.errors)

    def test_create_payment_recurring_requires_valid_interval(self):
        with self.assertRaises(ValidationError) as context:
            self.client.create_payment(
                amount=1000,
                currency="HTG",
                payment_method="lakaypay_card",
                recurring=True,
                recurring_interval="fortnightly",
            )

        self.assertIn("recurring_interval", context.exception.errors)

    @patch("requests.Session.request")
    def test_get_payment_not_found(self, mock_request):
        mock_request.return_value = self._mock_response(
            404,
            {
                "success": False,
                "error": "transaction_not_found",
                "message": "Transaction not found",
            },
        )

        with self.assertRaises(NotFoundError):
            self.client.get_payment("invalid_txn")

    @patch("requests.Session.request")
    def test_get_payment_url_encodes_transaction_id(self, mock_request):
        mock_request.return_value = self._mock_response(200, {"success": True})

        self.client.get_payment("txn/123?x=1")

        args, _ = mock_request.call_args
        self.assertEqual(args[1], "https://api.tranzak.co/api/gateway/v1/payments/txn%2F123%3Fx%3D1")

    @patch("requests.Session.request")
    def test_get_payment_by_reference_url_encodes_reference(self, mock_request):
        mock_request.return_value = self._mock_response(200, {"success": True})

        self.client.get_payment_by_reference("ORDER/123")

        args, _ = mock_request.call_args
        self.assertEqual(args[1], "https://api.tranzak.co/api/gateway/v1/payments/reference/ORDER%2F123")

    @patch("requests.Session.request")
    def test_list_payments_rate_limit(self, mock_request):
        mock_request.return_value = self._mock_response(
            429,
            {
                "success": False,
                "error": "rate_limit_exceeded",
                "message": "Too many requests",
                "retry_after": 60,
            },
        )

        with self.assertRaises(RateLimitError) as context:
            self.client.list_payments()

        self.assertEqual(context.exception.retry_after, 60)

    @patch("requests.Session.request")
    def test_list_payments_filters(self, mock_request):
        mock_request.return_value = self._mock_response(200, {"success": True, "data": [], "pagination": {}})

        self.client.list_payments(
            status="completed", payment_method="lakaypay_card",
            from_date="2026-07-01", to_date="2026-07-31", per_page=50,
        )

        args, kwargs = mock_request.call_args
        self.assertEqual(kwargs["params"], {
            "per_page": 50, "status": "completed", "payment_method": "lakaypay_card",
            "from_date": "2026-07-01", "to_date": "2026-07-31",
        })

    def test_list_payments_rejects_invalid_per_page(self):
        with self.assertRaises(ValidationError) as context:
            self.client.list_payments(per_page=200)

        self.assertIn("per_page", context.exception.errors)

    @patch("requests.Session.request")
    def test_get_subscription(self, mock_request):
        mock_request.return_value = self._mock_response(
            200,
            {"success": True, "data": {"subscription_id": "SUB_123", "status": "active"}},
        )

        response = self.client.get_subscription("SUB_123")

        self.assertEqual(response["data"]["status"], "active")
        args, _ = mock_request.call_args
        self.assertEqual(args[1], "https://api.tranzak.co/api/gateway/v1/subscriptions/SUB_123")

    @patch("requests.Session.request")
    def test_list_subscriptions(self, mock_request):
        mock_request.return_value = self._mock_response(200, {"success": True, "data": [], "pagination": {}})

        self.client.list_subscriptions(status="active")

        args, kwargs = mock_request.call_args
        self.assertEqual(args[1], "https://api.tranzak.co/api/gateway/v1/subscriptions")
        self.assertEqual(kwargs["params"], {"per_page": 20, "status": "active"})

    def test_list_subscriptions_rejects_invalid_status(self):
        with self.assertRaises(ValidationError):
            self.client.list_subscriptions(status="expired")

    @patch("requests.Session.request")
    def test_cancel_subscription(self, mock_request):
        mock_request.return_value = self._mock_response(
            200,
            {"success": True, "data": {"subscription_id": "SUB_123", "status": "cancelled"}},
        )

        response = self.client.cancel_subscription("SUB_123")

        self.assertEqual(response["data"]["status"], "cancelled")
        args, _ = mock_request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "https://api.tranzak.co/api/gateway/v1/subscriptions/SUB_123/cancel")

    @patch("requests.Session.request")
    def test_get_subscription_not_found(self, mock_request):
        mock_request.return_value = self._mock_response(
            404, {"success": False, "error": "subscription_not_found", "message": "Subscription not found"}
        )

        with self.assertRaises(NotFoundError):
            self.client.get_subscription("SUB_UNKNOWN")

    @patch("requests.Session.request")
    def test_server_error(self, mock_request):
        mock_request.return_value = self._mock_response(500, {"message": "Internal Server Error"})

        with self.assertRaises(ServerError):
            self.client.create_payment(1000, "HTG", "moncash", "Jean Dupont")

    @patch("requests.Session.request")
    def test_network_error(self, mock_request):
        mock_request.side_effect = requests.Timeout("timed out")

        with self.assertRaises(NetworkError):
            self.client.list_payments()


if __name__ == "__main__":
    unittest.main()
