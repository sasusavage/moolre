"""Admin dashboard. Deliberately unauthenticated — this is a learning sandbox.

Do not expose this on a public URL with real credentials attached. See README.
"""
import json
from datetime import datetime
from decimal import Decimal

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify

from app.config import Config
from app.models import db, Order, Transaction, WebhookEvent, Product, SmsLog
from app.services import moolre, payments
from app.services.moolre import MoolreError

admin_bp = Blueprint("admin", __name__)


@admin_bp.route("/")
def dashboard():
    orders = Order.query.order_by(Order.created_at.desc()).limit(10).all()

    paid = Order.query.filter_by(status="paid").all()
    revenue = sum(Decimal(str(o.amount)) for o in paid) if paid else Decimal("0")

    stats = {
        "orders_total": Order.query.count(),
        "orders_paid": len(paid),
        "orders_pending": Order.query.filter(
            Order.status.in_(["pending", "awaiting_payment", "awaiting_otp"])).count(),
        "orders_failed": Order.query.filter_by(status="failed").count(),
        "revenue": revenue,
        "webhooks": WebhookEvent.query.count(),
        "webhooks_rejected": WebhookEvent.query.filter_by(verified=False).count(),
    }

    # Wallet balance is a live call; the dashboard must still render without it.
    wallet, wallet_error = None, None
    if Config.SIMULATE:
        wallet_error = "Simulate mode — no live wallet call."
    elif Config.missing_credentials():
        wallet_error = "Missing credentials: " + ", ".join(Config.missing_credentials())
    else:
        try:
            wallet = moolre.account_balance()
        except MoolreError as exc:
            wallet_error = str(exc)

    return render_template("admin/dashboard.html", orders=orders, stats=stats,
                           wallet=wallet, wallet_error=wallet_error, config=Config,
                           missing=Config.missing_credentials())


@admin_bp.route("/orders")
def orders():
    status = request.args.get("status")
    query = Order.query
    if status:
        query = query.filter_by(status=status)
    rows = query.order_by(Order.created_at.desc()).limit(200).all()
    return render_template("admin/orders.html", orders=rows, active_status=status)


@admin_bp.route("/orders/<external_ref>")
def order_detail(external_ref):
    order = Order.query.filter_by(external_ref=external_ref).first_or_404()
    tx = Transaction.query.filter_by(external_ref=external_ref).all()
    events = WebhookEvent.query.filter_by(external_ref=external_ref) \
        .order_by(WebhookEvent.received_at.desc()).all()
    return render_template("admin/order_detail.html", order=order,
                           transactions=tx, events=events, config=Config)


@admin_bp.route("/orders/<external_ref>/poll", methods=["POST"])
def poll_order(external_ref):
    order = Order.query.filter_by(external_ref=external_ref).first_or_404()
    ok, message = payments.poll_order_status(order)
    flash(message, "success" if ok else "error")
    return redirect(url_for("admin.order_detail", external_ref=external_ref))


@admin_bp.route("/orders/<external_ref>/simulate", methods=["POST"])
def simulate_callback(external_ref):
    """Fire a fake webhook result locally, so the full lifecycle is visible
    before a public callback URL exists."""
    order = Order.query.filter_by(external_ref=external_ref).first_or_404()
    outcome = request.form.get("outcome", "1")

    try:
        tx_status = int(outcome)
    except ValueError:
        tx_status = 1

    payments.apply_payment_result(
        order.external_ref,
        tx_status,
        transaction_id=f"SIM{order.id}",
        amount=order.amount,
        value=order.amount,
        payer=order.customer_phone,
        payer_name=order.customer_name,
        note="Simulated locally from the admin panel",
    )
    payments.record_webhook(
        {"status": 1, "code": "SIM", "message": "Simulated",
         "data": {"externalref": order.external_ref, "txstatus": tx_status,
                  "amount": str(order.amount), "secret": "<simulated>"}},
        "127.0.0.1", True, note="Simulated from admin — not a real callback")

    flash(f"Simulated callback applied. Order is now '{order.status}'.", "success")
    return redirect(url_for("admin.order_detail", external_ref=external_ref))


@admin_bp.route("/transactions")
def transactions():
    rows = Transaction.query.order_by(Transaction.created_at.desc()).limit(200).all()
    return render_template("admin/transactions.html", transactions=rows)


@admin_bp.route("/webhooks")
def webhooks():
    rows = WebhookEvent.query.order_by(WebhookEvent.received_at.desc()).limit(100).all()
    return render_template("admin/webhooks.html", events=rows, config=Config)


@admin_bp.route("/wallet")
def wallet():
    """Live view of the Moolre wallet plus the transactions Moolre itself holds
    — useful for spotting anything our DB missed."""
    balance, remote_tx, error = None, [], None

    if Config.SIMULATE:
        error = "Simulate mode — live wallet calls are disabled."
    elif Config.missing_credentials():
        error = "Missing credentials: " + ", ".join(Config.missing_credentials())
    else:
        try:
            balance = moolre.account_balance()
            remote_tx = moolre.account_transactions(limit=25).get("transactions", []) or []
        except MoolreError as exc:
            error = str(exc)

    return render_template("admin/wallet.html", balance=balance,
                           remote_tx=remote_tx, error=error, config=Config)


@admin_bp.route("/wallet/set-callback", methods=["POST"])
def set_callback():
    """Register this deployment's webhook URL with your Moolre wallet."""
    url = (request.form.get("callback") or "").strip()
    if not url:
        flash("Enter the callback URL first.", "error")
        return redirect(url_for("admin.wallet"))

    if not url.startswith("https://"):
        flash("Moolre should call an https:// URL — a plain http endpoint is "
              "not safe for payment callbacks.", "error")
        return redirect(url_for("admin.wallet"))

    try:
        moolre.account_update(callback=url)
        flash(f"Callback set to {url}", "success")
    except MoolreError as exc:
        flash(f"Could not update callback: {exc}", "error")

    return redirect(url_for("admin.wallet"))


@admin_bp.route("/tools")
def tools():
    """Payment IDs and hosted links — the two 'POS' style collection methods."""
    return render_template("admin/tools.html", config=Config)


@admin_bp.route("/tools/payment-id", methods=["POST"])
def create_payment_id():
    phone = (request.form.get("phone") or "").strip()
    name = (request.form.get("name") or "").strip()

    if not phone or not name:
        flash("Phone and name are both required.", "error")
        return redirect(url_for("admin.tools"))

    try:
        data = moolre.generate_payment_id(phone, name)
        flash(f"Payment ID {data.get('paymentid')} created — customer dials "
              f"*203*{data.get('paymentid')}# to pay.", "success")
    except MoolreError as exc:
        flash(f"Failed: {exc}", "error")

    return redirect(url_for("admin.tools"))


@admin_bp.route("/tools/payment-link", methods=["POST"])
def create_payment_link():
    amount = (request.form.get("amount") or "").strip()
    email = (request.form.get("email") or "").strip()
    reusable = 1 if request.form.get("reusable") else 0

    try:
        Decimal(amount)
    except Exception:
        flash("Enter a valid amount.", "error")
        return redirect(url_for("admin.tools"))

    try:
        data = moolre.generate_payment_link(
            amount=amount, externalref=moolre.new_ref("LINK"),
            email=email, reusable=reusable)
        flash(f"Payment link created: {data.get('authorization_url')}", "success")
    except MoolreError as exc:
        flash(f"Failed: {exc}", "error")

    return redirect(url_for("admin.tools"))


@admin_bp.route("/health")
def health():
    """Cheap liveness probe for Coolify."""
    try:
        db.session.execute(db.text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    return jsonify({
        "ok": db_ok,
        "database": "up" if db_ok else "down",
        "simulate": Config.SIMULATE,
        "missing_credentials": Config.missing_credentials(),
    }), (200 if db_ok else 503)
