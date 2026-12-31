"""Tests over a real local HTTP server: what is really sent, and really received."""

import json
import threading
import unittest
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from tranzakht import (
    AuthenticationError,
    ConflictError,
    NetworkError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    TranzakClient,
    TranzakError,
    ValidationError,
)

KEY = "tk_test_0123456789"
JEAN = {"customer_name": "Jean Dupont"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _handle(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        parts = urlsplit(self.path)
        self.server.requests.append(
            {
                "method": self.command,
                "path": parts.path,
                "query": {k: v[0] for k, v in parse_qs(parts.query).items()},
                "headers": self.headers,
                "json": json.loads(body) if body else None,
            }
        )
        queue = self.server.replies
        status, headers, reply = queue.pop(0) if queue else (200, {}, {"success": True, "data": {}})
        raw = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_PATCH = _handle

    def log_message(self, *args):
        pass


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self.server = self._start()
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.client = TranzakClient(KEY, base_url=f"{self.origin}/api/gateway/v1", timeout=5)
        self.addCleanup(self.client.close)

    def _start(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.requests, server.replies = [], []
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def reply(self, status, body, **headers):
        self.server.replies.append((status, {k.replace("_", "-"): v for k, v in headers.items()}, body))

    @property
    def last(self):
        return self.server.requests[-1]


class TestSecurity(ServerTestCase):
    def test_redirect_is_not_followed_and_does_not_leak_the_key(self):
        other = self._start()
        for status in (301, 302, 307, 308):
            self.reply(status, {}, Location=f"http://localhost:{other.server_port}/stolen")
            with self.assertRaises(TranzakError) as context:
                self.client.get_payment("1")
            self.assertEqual(context.exception.status_code, status)
        self.assertEqual(other.requests, [])

    def test_base_url_must_be_https(self):
        for url in (
            "http://api.tranzak.co/api", "http://localhost.evil.test", "ftp://api.tranzak.co", "api.tranzak.co",
            "https://user:pass@api.tranzak.co", "https://api.tranzak.co/?a=1", "https://", "", None,
        ):
            with self.assertRaises(ValueError, msg=url):
                TranzakClient(KEY, base_url=url)
        TranzakClient(KEY, base_url="https://tranzak.mykaypa.com/api/gateway/v1")

    def test_invalid_key_is_refused_without_being_printed(self):
        for key in ("secret-key\n", " secret-key", "secret-key\r\nX-Evil: 1", "secret-k\u00e9y"):
            with self.assertRaises(ValueError) as context:
                TranzakClient(key)
            self.assertNotIn("secret", str(context.exception))

    def test_repr_does_not_contain_the_key(self):
        self.assertNotIn(KEY, repr(self.client))
        self.assertIn("mode=test", repr(self.client))

    def test_identifiers_cannot_change_the_endpoint(self):
        calls = (
            self.client.get_payment, self.client.get_payment_by_reference, self.client.verify_payment,
            self.client.get_checkout_session, self.client.cancel_subscription,
            self.client.tranzak_pay.cancel_payment, self.client.split.get_seller, self.client.cards.freeze_card,
        )
        for call in calls:
            for value in ("..", ".", "", " ", None, 12):
                with self.assertRaises(ValidationError):
                    call(value)
        self.assertEqual(self.server.requests, [])
        self.client.get_payment("../reference/x?a=1#b")
        self.assertEqual(self.last["path"], "/api/gateway/v1/payments/..%2Freference%2Fx%3Fa%3D1%23b")

    def test_a_page_that_is_not_json_is_not_a_success(self):
        self.reply(200, b"<html>maintenance</html>")
        with self.assertRaises(ServerError):
            self.client.create_payment(100, "HTG", "moncash", **JEAN)

    def test_success_false_is_not_a_success(self):
        self.reply(200, {"success": False, "error": "payment_processing_failed", "message": "Refused"})
        with self.assertRaises(TranzakError) as context:
            self.client.create_payment(100, "HTG", "moncash", **JEAN)
        self.assertEqual(context.exception.code, "payment_processing_failed")


class TestErrors(ServerTestCase):
    def test_status_mapping(self):
        cases = {
            400: TranzakError, 401: AuthenticationError, 402: TranzakError, 403: PermissionDeniedError,
            404: NotFoundError, 409: ConflictError, 422: ValidationError, 429: RateLimitError,
            500: ServerError, 503: ServerError,
        }
        for status, exception in cases.items():
            self.reply(status, {"success": False, "error": "some_code", "message": "Some message"})
            with self.assertRaises(exception) as context:
                self.client.health()
            self.assertIs(type(context.exception), exception)
            self.assertEqual(context.exception.status_code, status)
            self.assertEqual(context.exception.code, "some_code")

    def test_retry_after(self):
        self.reply(429, {"error": "rate_limit_exceeded", "retry_after": 60})
        self.reply(503, {"error": "provider_unavailable", "retryable": True}, Retry_After="30")
        self.reply(429, {"error": "x"}, Retry_After="Wed, 21 Oct 2026 07:28:00 GMT")
        for expected in (60, 30, None):
            with self.assertRaises(TranzakError) as context:
                self.client.health()
            self.assertEqual(context.exception.retry_after, expected)

    def test_error_without_json(self):
        self.reply(502, b"<html>Bad gateway</html>")
        with self.assertRaises(ServerError) as context:
            self.client.health()
        self.assertIsNone(context.exception.code)

    def test_connection_refused(self):
        client = TranzakClient(KEY, base_url="http://127.0.0.1:1", timeout=2)
        with self.assertRaises(NetworkError):
            client.health()


class TestPayments(ServerTestCase):
    def test_headers(self):
        self.client.health()
        self.assertEqual(self.last["headers"]["X-Api-Key"], KEY)
        self.assertTrue(self.last["headers"]["User-Agent"].startswith("tranzakht-python/"))

    def test_amounts_are_sent_as_exact_json_numbers(self):
        for amount, sent in (
            (500, 500), (132.5, 132.5), (Decimal("132.50"), 132.5), (Decimal("0.99") + 99, 99.99),
            (19.99 * 3, 59.97), (Decimal("500.00"), 500), (Decimal("9999999.99"), 9999999.99),
        ):
            self.client.create_payment(amount, "HTG", "natcash", **JEAN)
            self.assertEqual(self.last["json"]["amount"], sent)

    def test_bad_amounts_are_refused(self):
        for amount in (
            0, -5, 0.99, True, None, "500", float("nan"), float("inf"), Decimal("NaN"), Decimal("Infinity"),
            Decimal("sNaN"), Decimal("10.001"), 10.005, 1e300, Decimal("1e99"),
        ):
            with self.assertRaises(ValidationError, msg=repr(amount)) as context:
                self.client.create_payment(amount, "HTG", "moncash", **JEAN)
            self.assertIn("amount", context.exception.errors)
        self.assertEqual(self.server.requests, [])

    def test_bad_fields_are_refused(self):
        cases = {
            "customer_name": [None, "", " ", 5, "x" * 256], "customer_phone": ["1" * 21],
            "reference": ["x" * 256, 42], "description": ["x" * 501], "metadata": ["x", []],
        }
        for field, values in cases.items():
            for value in values:
                with self.assertRaises(ValidationError) as context:
                    self.client.create_payment(100, "HTG", "moncash", **{**JEAN, field: value})
                self.assertIn(field, context.exception.errors)
        for currency in ("EUR", "htg", None, ["HTG"]):
            with self.assertRaises(ValidationError):
                self.client.create_payment(100, currency, "moncash", **JEAN)

    def test_metadata_that_json_cannot_encode(self):
        for value in (Decimal("1"), float("nan"), object()):
            with self.assertRaises(ValidationError):
                self.client.create_payment(100, "HTG", "moncash", metadata={"a": value}, **JEAN)

    def test_checkout_session(self):
        self.reply(201, {"success": True, "session_id": "cs_1", "payment_url": "https://x.test"})
        session = self.client.create_checkout_session(
            1500, "HTG", "card", "Jean Dupont", reference="ORDER-1", platform="my-shop",
            platform_version="1.0", idempotency_key="order-1:attempt.1",
        )
        self.assertEqual(session["session_id"], "cs_1")
        self.assertEqual(self.last["headers"]["Idempotency-Key"], "order-1:attempt.1")
        self.assertEqual(
            self.last["json"],
            {
                "amount": 1500, "currency": "HTG", "payment_method": "card", "customer_name": "Jean Dupont",
                "reference": "ORDER-1", "platform": "my-shop", "platform_version": "1.0",
            },
        )
        with self.assertRaises(ValidationError):
            self.client.create_checkout_session(1500, "HTG", "lakaypay_card", "Jean Dupont")

    def test_bad_idempotency_keys(self):
        for key in ("", "a b", "a\r\nX-Evil: 1", "\u00e9", "x" * 256, 5):
            with self.assertRaises(ValidationError):
                self.client.create_checkout_session(100, "HTG", "card", "Jean", idempotency_key=key)
        self.assertEqual(self.server.requests, [])

    def test_iter_payments(self):
        for page in (1, 2):
            self.reply(200, {"data": [{"n": page}], "pagination": {"current_page": page, "last_page": 2}})
        self.assertEqual(list(self.client.iter_payments(status="completed")), [{"n": 1}, {"n": 2}])
        self.assertEqual(self.last["query"], {"per_page": "100", "status": "completed", "page": "2"})

    def test_iter_payments_stops_if_the_page_is_ignored(self):
        for _ in range(2):
            self.reply(200, {"data": [{"n": 1}], "pagination": {"current_page": 1, "last_page": 9}})
        with self.assertRaises(TranzakError):
            list(self.client.iter_payments())

    def test_dates(self):
        from datetime import date

        self.client.list_payments(from_date=date(2026, 12, 1), to_date="2026-12-31")
        self.assertEqual(self.last["query"]["from_date"], "2026-12-01")
        for value in ("20261201", "2026-13-01", "01/12/2026", 5):
            with self.assertRaises(ValidationError):
                self.client.list_payments(from_date=value)

    def test_iter_events(self):
        self.reply(200, {"data": [{"id": 1}], "next_cursor": "c1", "has_more": True})
        self.reply(200, {"data": [{"id": 2}], "next_cursor": "c2", "has_more": False})
        self.assertEqual([event["id"] for event in self.client.iter_events()], [1, 2])
        self.assertEqual(self.last["query"], {"limit": "100", "after": "c1"})


class TestRoutes(ServerTestCase):
    """Every simple method calls the documented verb, path, query and body."""

    def test_routes(self):
        c, pay, split, cards = self.client, self.client.tranzak_pay, self.client.split, self.client.cards
        payouts, t = self.client.payouts, "/api/treasury/v1"
        marie = ("Marie", "Joseph", "1995-04-12", "marie@example.com", "+50937123456", "national_id")
        person = {
            "first_name": "Marie", "last_name": "Joseph", "date_of_birth": "1995-04-12",
            "email": "marie@example.com", "phone": "+50937123456", "document_type": "national_id",
        }
        web = {"origin": "https://shop.example.com", "layout": "inline"}
        g, p, s, k = "/api/gateway/v1", "/api/gateway/v1/tranzak-pay", "/api/split/v1", "/api/cards/v1"
        cases = [
            (lambda: c.get_payment_by_reference("A"), "GET", f"{g}/payments/reference/A", {}, None),
            (lambda: c.verify_payment("1"), "POST", f"{g}/payments/1/verify", {}, None),
            (lambda: c.get_checkout_session("cs_1"), "GET", f"{g}/checkout-sessions/cs_1", {}, None),
            (lambda: c.list_payment_methods(), "GET", f"{g}/payment-methods", {}, None),
            (lambda: c.get_exchange_rate(), "GET", f"{g}/exchange-rate", {}, None),
            (lambda: c.get_exchange_rate(500), "GET", f"{g}/exchange-rate", {"amount": "500"}, None),
            (lambda: c.health(), "GET", f"{g}/health", {}, None),
            (lambda: c.list_events("cur", 5), "GET", f"{g}/events", {"limit": "5", "after": "cur"}, None),
            (lambda: pay.get_payment("tzpay_1"), "GET", f"{p}/payments/tzpay_1", {}, None),
            (lambda: pay.cancel_payment("tzpay_1"), "POST", f"{p}/payments/tzpay_1/cancel", {}, None),
            (lambda: pay.list_refunds("tzpay_1"), "GET", f"{p}/payments/tzpay_1/refunds", {}, None),
            (lambda: pay.get_quote(25, "USD"), "GET", f"{p}/quote", {"amount": "25", "currency": "USD"}, None),
            (lambda: pay.create_payment(25, "USD", expires_in=600), "POST", f"{p}/payments", {},
             {"amount": 25, "currency": "USD", "expires_in": 600}),
            (lambda: split.create_connect_session("https://a.test/r", "u1"), "POST", f"{s}/connect-sessions", {},
             {"return_url": "https://a.test/r", "external_ref": "u1"}),
            (lambda: split.get_connect_session("cs_1"), "GET", f"{s}/connect-sessions/cs_1", {}, None),
            (lambda: split.list_sellers(2), "GET", f"{s}/sellers", {"page": "2"}, None),
            (lambda: split.get_seller("sel_1"), "GET", f"{s}/sellers/sel_1", {}, None),
            (lambda: split.get_payment("spo_1"), "GET", f"{s}/payments/spo_1", {}, None),
            (lambda: split.get_refund("rfd_1"), "GET", f"{s}/refunds/rfd_1", {}, None),
            (lambda: payouts.get_balance(), "GET", f"{t}/balance", {}, None),
            (lambda: payouts.authorize_payout(1000, "moncash", "+509 3700-0000", "PAY-1", "October"), "POST",
             f"{t}/payouts/authorize", {},
             {"amount": 1000, "network": "moncash", "receiver": "50937000000", "reference": "PAY-1",
              "description": "October"}),
            (lambda: payouts.authorize_payout(Decimal("25.50"), "natcash", "32000000", "PAY-2"), "POST",
             f"{t}/payouts/authorize", {},
             {"amount": 25.5, "network": "natcash", "receiver": "50932000000", "reference": "PAY-2"}),
            (lambda: payouts.send_payout("ptk_1"), "POST", f"{t}/payouts", {}, {"authorization_token": "ptk_1"}),
            (lambda: payouts.get_payout("PAY_1"), "GET", f"{t}/payouts/PAY_1", {}, None),
            (lambda: payouts.get_payout_by_reference("PAY-1"), "GET", f"{t}/payouts/reference/PAY-1", {}, None),
            (lambda: payouts.list_payouts(), "GET", f"{t}/payouts", {}, None),
            (lambda: payouts.list_payouts("completed", 50), "GET", f"{t}/payouts",
             {"status": "completed", "per_page": "50"}, None),
            (lambda: cards.get_balance(), "GET", f"{k}/balance", {}, None),
            (lambda: cards.create_person(*marie, "u1"), "POST", f"{k}/persons", {}, {**person, "reference": "u1"}),
            (lambda: cards.list_persons(), "GET", f"{k}/persons", {}, None),
            (lambda: cards.get_person("per_1"), "GET", f"{k}/persons/per_1", {}, None),
            (lambda: cards.update_person("per_1", last_name="I"), "PATCH", f"{k}/persons/per_1", {},
             {"last_name": "I"}),
            (lambda: cards.create_verification_link("per_1"), "POST", f"{k}/persons/per_1/verification-link", {}, None),
            (lambda: cards.request_card("o1", 25, *marie), "POST", f"{k}/cards/requests", {},
             {**person, "reference": "o1", "initial_amount": "25.00"}),
            (lambda: cards.authorize_card("per_1", "o1"), "POST", f"{k}/cards/authorize", {},
             {"person_id": "per_1", "reference": "o1"}),
            (lambda: cards.create_card("tok"), "POST", f"{k}/cards", {}, {"authorization_token": "tok"}),
            (lambda: cards.list_cards(status="active", per_page=5), "GET", f"{k}/cards",
             {"status": "active", "per_page": "5"}, None),
            (lambda: cards.get_card("card_1"), "GET", f"{k}/cards/card_1", {}, None),
            (lambda: cards.list_transactions("card_1"), "GET", f"{k}/cards/card_1/transactions", {}, None),
            (lambda: cards.freeze_card("card_1"), "POST", f"{k}/cards/card_1/freeze", {}, None),
            (lambda: cards.unfreeze_card("card_1"), "POST", f"{k}/cards/card_1/unfreeze", {}, None),
            (lambda: cards.revoke_card("card_1"), "POST", f"{k}/cards/card_1/revocations", {}, None),
            (lambda: cards.get_revocations("card_1"), "GET", f"{k}/cards/card_1/revocations", {}, None),
            (lambda: cards.authorize_recharge("card_1", 100, "t1"), "POST",
             f"{k}/cards/card_1/recharges/authorize", {}, {"amount": 100, "reference": "t1"}),
            (lambda: cards.recharge_card("card_1", "tok"), "POST", f"{k}/cards/card_1/recharges", {},
             {"authorization_token": "tok"}),
            (lambda: cards.list_recharges("card_1"), "GET", f"{k}/cards/card_1/recharges", {}, None),
            (lambda: cards.create_widget_session("card_1", **web), "POST",
             f"{k}/cards/card_1/widget-sessions", {}, web),
            (lambda: cards.create_widget_session("card_1", native=True), "POST",
             f"{k}/cards/card_1/widget-sessions", {}, {"client": "native"}),
        ]
        for call, method, path, query, body in cases:
            with self.subTest(f"{method} {path}"):
                self.reply(202, {"success": True, "marker": path})
                self.assertEqual(call()["marker"], path)
                sent = {key: self.last[key] for key in ("method", "path", "query", "json")}
                self.assertEqual(sent, {"method": method, "path": path, "query": query, "json": body})
                self.assertEqual(self.last["headers"]["X-Api-Key"], KEY)


class TestResources(ServerTestCase):
    def test_tranzak_pay_refund_needs_an_idempotency_key(self):
        pay = self.client.tranzak_pay
        with self.assertRaises(TypeError):
            pay.refund_payment("tzpay_1")
        for key in (None, "", "short", "x" * 101):
            with self.assertRaises(ValidationError):
                pay.refund_payment("tzpay_1", idempotency_key=key)
        self.assertEqual(self.server.requests, [])
        pay.refund_payment("tzpay_1", amount=5, reason="Returned", idempotency_key="refund-1-a")
        self.assertEqual(self.last["path"], "/api/gateway/v1/tranzak-pay/payments/tzpay_1/refund")
        self.assertEqual(self.last["json"], {"amount": 5, "reason": "Returned"})
        self.assertEqual(self.last["headers"]["Idempotency-Key"], "refund-1-a")

    def test_an_invalid_refund_amount_never_becomes_a_full_refund(self):
        for amount in (0, -1, float("nan"), "5"):
            with self.assertRaises(ValidationError):
                self.client.tranzak_pay.refund_payment("tzpay_1", amount=amount, idempotency_key="refund-1-a")
        self.assertEqual(self.server.requests, [])

    def test_split_payment(self):
        sellers = [{"seller_id": "sel_a", "amount": 0.1}, {"seller_id": "sel_b", "amount": Decimal("0.20")}]
        self.client.split.create_payment(0.3, "HTG", sellers, reference="o1", idempotency_key="o1")
        self.assertEqual(self.last["path"], "/api/split/v1/payments")
        self.assertEqual(self.last["headers"]["Idempotency-Key"], "o1")
        self.assertEqual(
            self.last["json"],
            {
                "amount": 0.3, "currency": "HTG", "reference": "o1",
                "sellers": [{"seller_id": "sel_a", "amount": 0.1}, {"seller_id": "sel_b", "amount": 0.2}],
            },
        )

    def test_split_refuses_inconsistent_sellers(self):
        one = {"seller_id": "sel_a", "amount": 100}
        for sellers in (
            [], None, "x", [one, one], [{"seller_id": "sel_a", "amount": 99}], [{"amount": 100}], [None],
            [{"seller_id": "sel_a", "amount": -100}], [{"seller_id": f"sel_{i}", "amount": 5} for i in range(21)],
        ):
            with self.assertRaises(ValidationError, msg=repr(sellers)):
                self.client.split.create_payment(100, "HTG", sellers)
        for url in ("http://shop.test", "javascript:alert(1)", None):
            with self.assertRaises(ValidationError):
                self.client.split.create_connect_session(url)

    def test_split_iter_sellers(self):
        self.reply(200, {"data": [{"seller_id": "a"}], "has_more": True})
        self.reply(200, {"data": [{"seller_id": "b"}], "has_more": False})
        self.assertEqual([seller["seller_id"] for seller in self.client.split.iter_sellers()], ["a", "b"])

    def test_split_refund(self):
        split = self.client.split
        with self.assertRaises(TypeError):
            split.create_refund("spo_1")
        bad = [
            {"idempotency_key": None}, {"idempotency_key": ""}, {"amount": 0}, {"amount": "5"},
            {"amount": float("nan")}, {"seller_id": ""}, {"receiver": "3700"}, {"receiver": ""}, {"reason": "x" * 501},
        ]
        for change in bad:
            with self.subTest(change), self.assertRaises(ValidationError):
                split.create_refund("spo_1", **{"idempotency_key": "r-1", **change})
        with self.assertRaises(ValidationError):
            split.create_refund("", idempotency_key="r-1")
        self.assertEqual(self.server.requests, [])

        split.create_refund("spo_1", idempotency_key="r-1")
        self.assertEqual(self.last["path"], "/api/split/v1/refunds")
        self.assertEqual(self.last["headers"]["Idempotency-Key"], "r-1")
        self.assertEqual(self.last["json"], {"payment_id": "spo_1"})
        split.create_refund(
            "spo_1", idempotency_key="r-2", amount=500, seller_id="sel_a", receiver="37 00 00 00", reason="Returned"
        )
        self.assertEqual(
            self.last["json"],
            {"payment_id": "spo_1", "amount": 500, "seller_id": "sel_a", "receiver": "50937000000",
             "reason": "Returned"},
        )

    def test_payout_validation(self):
        payouts = self.client.payouts
        good = {"amount": 1000, "network": "moncash", "receiver": "50937000000", "reference": "PAY-1"}
        bad = [
            {"amount": 0}, {"amount": -5}, {"amount": "1000"}, {"amount": 10.005}, {"amount": True},
            {"network": "card"}, {"network": None}, {"receiver": "3700000"}, {"receiver": "15093700000"},
            {"receiver": 50937000000}, {"receiver": None}, {"receiver": "50937000000\n"},
            {"receiver": "\u0663\u0667000000"}, {"reference": ""}, {"reference": "a b"}, {"reference": "x" * 101},
            {"reference": None}, {"description": "x" * 101},
        ]
        for change in bad:
            with self.subTest(change), self.assertRaises(ValidationError):
                payouts.authorize_payout(**{**good, **change})
        for call in (
            lambda: payouts.send_payout(""), lambda: payouts.send_payout(None), lambda: payouts.get_payout(".."),
            lambda: payouts.list_payouts("paid"), lambda: payouts.list_payouts(per_page=101),
        ):
            with self.assertRaises(ValidationError):
                call()
        self.assertEqual(self.server.requests, [])

    def test_payout_errors_keep_the_api_code(self):
        for status, code, error in (
            (402, "insufficient_wallet_balance", TranzakError),
            (403, "live_key_required", PermissionDeniedError),
            (409, "reference_already_used", ConflictError),
            (410, "authorization_expired", TranzakError),
            (422, "daily_limit_exceeded", ValidationError),
            (503, "payouts_paused", ServerError),
        ):
            with self.subTest(code):
                self.reply(status, {"success": False, "error": code, "message": "No"})
                with self.assertRaises(error) as caught:
                    self.client.payouts.send_payout("ptk_secret")
                self.assertEqual((caught.exception.code, caught.exception.status_code), (code, status))
                self.assertNotIn("ptk_secret", str(caught.exception))

    def test_cards_validation(self):
        cards = self.client.cards
        marie = ("Marie", "Joseph", "1995-04-12", "marie@example.com", "+50937123456", "national_id")
        calls = [
            lambda: cards.create_person(*marie[:5], "selfie", "u1"),
            lambda: cards.create_person("Marie", "Joseph", None, *marie[3:], "u1"),
            lambda: cards.request_card("o1", 4.99, *marie),
            lambda: cards.update_person("per_1"),
            lambda: cards.create_card(""),
            lambda: cards.list_cards(status="lost"),
            lambda: cards.create_widget_session("card_1"),
            lambda: cards.create_widget_session("card_1", "http://shop.test"),
            lambda: cards.create_widget_session("card_1", "https://shop.test", native=True),
            lambda: cards.create_widget_session("card_1", "https://shop.test", permissions=["admin"]),
        ]
        for index, call in enumerate(calls):
            with self.subTest(index), self.assertRaises(ValidationError):
                call()
        self.assertEqual(self.server.requests, [])


if __name__ == "__main__":
    unittest.main()
