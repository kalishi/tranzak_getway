"""The example shop, against a fake Tranzak that follows the documented behaviour."""

import hashlib
import hmac
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from tranzakht import NetworkError, TranzakClient, ValidationError

try:
    import flask
except ImportError:
    flask = None

SECRET = "test_webhook_secret"
EXAMPLE = pathlib.Path(__file__).parent.parent / "examples" / "flask_shop.py"


class FakeTranzak:
    """Only the three methods the shop uses, with the real signatures."""

    def __init__(self):
        self.payments, self.keys, self.down = {}, {}, False

    def create_checkout_session(self, **fields):
        self._check()
        key = fields.pop("idempotency_key")
        if key in self.keys:
            return self.keys[key]
        transaction_id = str(1000 + len(self.payments))
        amount, currency = fields["amount"], fields["currency"]
        if currency == "USD" and fields["payment_method"] != "card":
            amount, currency = amount * 130, "HTG"
        self.payments[transaction_id] = {
            "transaction_id": transaction_id, "amount": f"{amount:.2f}", "currency": currency,
            "status": "processing", "reference": fields["reference"],
        }
        self.keys[key] = {
            "transaction_id": transaction_id, "amount": amount, "currency": currency,
            "payment_url": f"https://pay.test/{transaction_id}",
        }
        return self.keys[key]

    def get_payment(self, transaction_id):
        self._check()
        return {"success": True, "data": dict(self.payments[transaction_id])}

    verify_payment = get_payment

    def _check(self):
        if self.down:
            raise NetworkError("down")


def sign(message):
    return hmac.new(SECRET.encode(), message.encode(), hashlib.sha256).hexdigest()


@unittest.skipIf(flask is None, "flask is not installed")
class TestFlaskShop(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        environment = {"TRANZAK_API_KEY": "tk_test_x", "TRANZAK_WEBHOOK_SECRET": SECRET}
        spec = importlib.util.spec_from_file_location("flask_shop", EXAMPLE)
        self.shop = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, environment):
            spec.loader.exec_module(self.shop)
        self.shop.app.config["DATABASE"] = os.path.join(folder.name, "shop.sqlite3")
        self.shop.app.logger.disabled = True
        self.tranzak = self.shop.client = mock.Mock(spec=TranzakClient, wraps=FakeTranzak())
        self.fake = self.tranzak._mock_wraps
        self.fulfilled = []
        self.shop.fulfil = lambda order: self.fulfilled.append(order["reference"])
        self.cli = self.shop.app.test_cli_runner()
        self.assertEqual(self.cli.invoke(args=["init-shop"]).exit_code, 0)
        self.web = self.shop.app.test_client()

    def pay(self, method="moncash"):
        return self.web.post("/orders/1/pay", data={"method": method, "amount": "1"})

    def webhook(self, transaction_id, event="payment.success", signature=None):
        body = json.dumps({"event": event, "timestamp": 1, "data": {"transaction_id": transaction_id}})
        headers = {"X-Tranzak-Signature": signature or sign(body)}
        return self.web.post("/webhooks/tranzak", data=body, headers=headers).status_code

    def page(self):
        return self.web.get("/orders/1").get_data(as_text=True)

    def test_paid_once_whatever_arrives(self):
        self.assertEqual(self.pay().location, "https://pay.test/1000")
        self.assertEqual(self.fake.payments["1000"]["amount"], "500.00")  # not the 1 sent by the browser
        self.assertEqual(self.webhook("1000"), 200)  # signed, but Tranzak still says "processing"
        self.assertEqual(self.fulfilled, [])
        self.fake.payments["1000"]["status"] = "completed"
        for _ in range(3):
            self.assertEqual(self.webhook("1000"), 200)
        self.cli.invoke(args=["reconcile"])
        self.assertEqual(len(self.fulfilled), 1)
        self.assertIn("paid", self.page())
        self.assertEqual(self.pay().location, "/orders/1")
        self.assertEqual(len(self.fake.payments), 1)

    def test_double_click_creates_one_payment(self):
        self.assertEqual(self.pay().location, self.pay().location)
        self.assertEqual(len(self.fake.payments), 1)

    def test_new_attempt_after_a_failure_and_late_success(self):
        self.pay("card")
        self.fake.payments["1000"]["status"] = "failed"
        self.assertEqual(self.webhook("1000", "payment.failed"), 200)
        self.assertEqual(self.pay("card").location, "https://pay.test/1001")
        self.fake.payments["1000"]["status"] = "completed"  # another card on the first page
        self.webhook("1000")
        self.assertEqual(len(self.fulfilled), 1)

    def test_forged_webhook(self):
        self.pay()
        self.fake.payments["1000"]["status"] = "completed"
        self.assertEqual(self.webhook("1000", signature="0" * 64), 403)
        self.assertEqual(self.fulfilled, [])

    def test_amount_mismatch_is_not_fulfilled(self):
        self.pay()
        self.fake.payments["1000"].update(status="completed", amount="5.00")
        self.webhook("1000")
        self.assertEqual(self.fulfilled, [])

    def test_usd_price_charged_in_htg(self):
        with self.shop.app.app_context(), self.shop.db() as db:
            db.execute("UPDATE orders SET price = 30, currency = 'USD'")
        self.pay()
        self.fake.payments["1000"]["status"] = "completed"
        self.webhook("1000")
        self.assertEqual(len(self.fulfilled), 1)

    def test_tranzak_unavailable(self):
        self.fake.down = True
        response = self.pay()
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("down", response.get_data(as_text=True))
        self.fake.down = False
        self.pay()
        self.fake.down = True
        self.assertEqual(self.webhook("1000"), 503)
        self.assertEqual(self.cli.invoke(args=["reconcile"]).exit_code, 0)

    def test_refused_method(self):
        self.tranzak.create_checkout_session.side_effect = ValidationError("no")
        self.assertEqual(self.pay("crypto").status_code, 400)

    def test_unknown_payment_asks_for_a_retry(self):
        self.assertEqual(self.webhook("9999"), 404)

    def test_return_page(self):
        self.pay()
        self.fake.payments["1000"]["status"] = "completed"
        query = "transaction_id=1000&status=success&amount=500.00"
        self.assertEqual(self.web.get(f"/pay/return?{query}&signature={'0' * 64}").status_code, 403)
        self.assertEqual(self.fulfilled, [])
        response = self.web.get(f"/pay/return?{query}&signature={sign(query)}")
        self.assertEqual(response.location, "/orders/1")
        self.assertEqual(len(self.fulfilled), 1)

    def test_reconcile_and_refund(self):
        self.pay()
        self.assertIn("Checking", self.page())
        self.fake.payments["1000"]["status"] = "completed"
        self.cli.invoke(args=["reconcile"])
        self.assertIn("paid", self.page())
        self.fake.payments["1000"]["status"] = "refunded"
        self.webhook("1000", "payment.refunded")
        self.assertIn("refunded", self.page())


if __name__ == "__main__":
    unittest.main()
