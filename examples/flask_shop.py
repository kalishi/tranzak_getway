"""
A complete small shop: pay, webhook, return page, reconciliation.

    pip install tranzakht flask
    export TRANZAK_API_KEY=tk_test_...
    export TRANZAK_WEBHOOK_SECRET=...
    flask --app examples/flask_shop.py init-shop
    flask --app examples/flask_shop.py run
    flask --app examples/flask_shop.py reconcile     # every minute, with cron

One rule holds everything together: `settle()` is the ONLY place where an order
becomes paid, and it always asks Tranzak. The webhook, the return page and the
reconciliation only say "go and check this payment".

Before using this for real: check that the logged-in user owns the order, and add
CSRF protection to /orders/<id>/pay (but not to the webhook, which is signed).
"""

import os
import sqlite3

from flask import Flask, abort, g, redirect, request, url_for

from tranzakht import (
    SignatureVerificationError,
    TranzakClient,
    TranzakError,
    ValidationError,
    construct_event,
    is_payment_confirmed,
    parse_return_url,
)

app = Flask(__name__)
app.config["DATABASE"] = os.environ.get("SHOP_DATABASE", "shop.sqlite3")

# Tranzak waits 15 seconds for the answer to a webhook: stay below.
client = TranzakClient(os.environ["TRANZAK_API_KEY"], timeout=10)
WEBHOOK_SECRET = os.environ["TRANZAK_WEBHOOK_SECRET"]

# One order can have several payments: a customer can fail, then try again.
SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    reference TEXT NOT NULL UNIQUE,
    price INTEGER NOT NULL,
    currency TEXT NOT NULL,
    customer_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'unpaid'       -- unpaid, paid, refunded
);
CREATE TABLE IF NOT EXISTS payments (
    transaction_id TEXT PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    amount TEXT NOT NULL,                       -- what Tranzak charges, not the price
    currency TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'      -- pending, completed, failed, refunded
);
"""


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_error):
    if "db" in g:
        g.pop("db").close()


def find_order(order_id):
    return db().execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone() or abort(404)


def fulfil(order):
    """Send the email, open the access, prepare the parcel... Called once per order."""
    app.logger.info("Order %s is paid", order["reference"])


def settle(transaction_id, ask_provider=False):
    """
    Read a payment from Tranzak and update its order. Safe to call many times.

    Returns False if this payment is not in our database.
    """
    payment = db().execute("SELECT * FROM payments WHERE transaction_id = ?", (transaction_id,)).fetchone()
    if payment is None:
        return False
    order = find_order(payment["order_id"])

    if ask_provider:
        client.verify_payment(transaction_id)
    remote = client.get_payment(transaction_id)
    status = remote["data"]["status"]

    if status == "completed":
        if not is_payment_confirmed(
            remote, amount=payment["amount"], currency=payment["currency"], reference=order["reference"]
        ):
            app.logger.error("Payment %s does not match its order", transaction_id)
            return True
        with db():
            db().execute("UPDATE payments SET status = 'completed' WHERE transaction_id = ?", (transaction_id,))
            # The condition makes it atomic: two simultaneous calls cannot both win.
            won = db().execute(
                "UPDATE orders SET status = 'paid' WHERE id = ? AND status = 'unpaid'", (order["id"],)
            ).rowcount
        if won:
            fulfil(order)
        elif payment["status"] != "completed" and order["status"] == "paid":
            app.logger.error("Order %s was paid twice: refund %s", order["reference"], transaction_id)
    elif status in ("failed", "refunded"):
        with db():
            db().execute("UPDATE payments SET status = ? WHERE transaction_id = ?", (status, transaction_id))
            if status == "refunded":
                db().execute("UPDATE orders SET status = 'refunded' WHERE id = ?", (order["id"],))
    return True


@app.get("/orders/<int:order_id>")
def show_order(order_id):
    order = find_order(order_id)
    if order["status"] != "unpaid":
        return f"<p>Order {order['reference']}: {order['status']}</p>"
    waiting = db().execute(
        "SELECT 1 FROM payments WHERE order_id = ? AND status = 'pending'", (order_id,)
    ).fetchone()
    message = "Checking your payment, refresh this page in a moment." if waiting else "Not paid yet."
    buttons = "".join(
        f'<button name="method" value="{method}">{method}</button>' for method in ("moncash", "natcash", "card")
    )
    return (
        f"<p>Order {order['reference']}: {order['price']} {order['currency']}. {message}</p>"
        f'<form method="post" action="{url_for("pay", order_id=order_id)}">{buttons}</form>'
    )


@app.post("/orders/<int:order_id>/pay")
def pay(order_id):
    order = find_order(order_id)
    method = request.form.get("method", "moncash")

    try:
        # The customer may have paid a previous attempt without coming back.
        for row in db().execute(
            "SELECT transaction_id FROM payments WHERE order_id = ? AND status = 'pending'", (order_id,)
        ).fetchall():
            settle(row["transaction_id"], ask_provider=True)
        if find_order(order_id)["status"] != "unpaid":
            return redirect(url_for("show_order", order_id=order_id))

        # Same attempt, same key: a double click or a network retry never charges twice.
        # The key changes only after a failure, or with another method.
        failures = db().execute(
            "SELECT COUNT(*) FROM payments WHERE order_id = ? AND status = 'failed'", (order_id,)
        ).fetchone()[0]
        session = client.create_checkout_session(
            amount=order["price"],  # from our database, never from the browser
            currency=order["currency"],
            payment_method=method,
            customer_name=order["customer_name"],
            reference=order["reference"],
            idempotency_key=f"{order['reference']}-{method}-{failures + 1}",
        )
    except ValidationError as error:
        app.logger.warning("Refused payment for %s: %s", order["reference"], error)
        return "This payment method cannot be used for this order.", 400
    except TranzakError as error:
        # Never show the raw error to a customer.
        app.logger.error("Tranzak error for %s: %s %s", order["reference"], type(error).__name__, error.code)
        return "The payment service is not available. Please try again in a moment.", 503

    # Save BEFORE redirecting. A USD price can be charged in HTG: keep what Tranzak says.
    with db():
        db().execute(
            "INSERT OR IGNORE INTO payments (transaction_id, order_id, amount, currency) VALUES (?, ?, ?, ?)",
            (session["transaction_id"], order_id, str(session["amount"]), session["currency"]),
        )
    return redirect(session["payment_url"])


@app.post("/webhooks/tranzak")
def tranzak_webhook():
    try:
        event = construct_event(request.get_data(), request.headers.get("X-Tranzak-Signature"), WEBHOOK_SECRET)
    except SignatureVerificationError:
        return "", 403
    if not event["event"].startswith("payment."):
        return "", 200
    try:
        known = settle(event["data"]["transaction_id"])
    except TranzakError:
        return "", 503  # Not a 2xx: Tranzak will send the event again.
    return "", 200 if known else 404


@app.get("/pay/return")
def pay_return():
    try:
        params = parse_return_url(request.query_string, WEBHOOK_SECRET)
    except SignatureVerificationError:
        return "Invalid link.", 403
    try:
        settle(params["transaction_id"])
    except TranzakError:
        pass  # The webhook or the reconciliation will finish the job.
    payment = db().execute(
        "SELECT order_id FROM payments WHERE transaction_id = ?", (params["transaction_id"],)
    ).fetchone() or abort(404)
    return redirect(url_for("show_order", order_id=payment["order_id"]))


@app.cli.command("reconcile")
def reconcile():
    """Check the pending payments. No webhook is guaranteed for an expired payment."""
    for row in db().execute("SELECT transaction_id FROM payments WHERE status = 'pending'").fetchall():
        try:
            settle(row["transaction_id"], ask_provider=True)
        except TranzakError as error:
            app.logger.warning("Will retry %s: %s", row["transaction_id"], error.code)


@app.cli.command("init-shop")
def init_shop():
    """Create the tables and one order to try the shop: /orders/1"""
    db().executescript(SCHEMA)
    with db():
        db().execute(
            "INSERT OR IGNORE INTO orders (id, reference, price, currency, customer_name) "
            "VALUES (1, 'ORDER-' || lower(hex(randomblob(6))), 500, 'HTG', 'Jean Dupont')"
        )
