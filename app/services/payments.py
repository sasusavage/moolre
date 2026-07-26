"""Order + transaction state transitions.

Kept out of the routes so the payment lifecycle lives in one readable place.
"""
import json
import logging
from datetime import datetime
from decimal import Decimal

from app.config import Config, TX_STATUS
from app.models import db, Order, OrderItem, Transaction, WebhookEvent
from app.services import moolre
from app.services.moolre import MoolreError, new_ref

log = logging.getLogger(__name__)


def create_order(customer_name, customer_phone, network, cart, method="prompt"):
    """cart: [(Product, quantity), ...]. Creates the order in 'pending'."""
    total = sum(Decimal(str(p.price)) * q for p, q in cart)

    order = Order(
        external_ref=new_ref("ORDER"),
        customer_name=customer_name,
        customer_phone=customer_phone,
        network=network,
        amount=total,
        currency=Config.CURRENCY,
        status="pending",
        method=method,
    )
    db.session.add(order)
    db.session.flush()   # assigns order.id before we attach items

    for product, quantity in cart:
        db.session.add(OrderItem(
            order_id=order.id,
            product_id=product.id,
            product_name=product.name,
            unit_price=product.price,
            quantity=quantity,
        ))

    db.session.commit()
    return order


def start_prompt_payment(order, otpcode=""):
    """Push a MoMo prompt to the customer's phone.

    Returns (ok, message). A True here means the prompt was SENT — the money is
    not confirmed until the webhook lands.
    """
    tx = Transaction(
        external_ref=order.external_ref,
        direction="in",
        channel=order.network,
        counterparty=order.customer_phone,
        counterparty_name=order.customer_name,
        amount=order.amount,
        currency=order.currency,
        status="pending",
        reference=f"Order {order.external_ref}",
    )
    db.session.add(tx)

    if Config.SIMULATE:
        order.status = "awaiting_payment"
        db.session.commit()
        return True, "SIMULATED: prompt would be sent. Use the admin panel to fake the callback."

    try:
        result = moolre.request_payment(
            payer=order.customer_phone,
            amount=order.amount,
            externalref=order.external_ref,
            network=order.network,
            reference=f"Order {order.external_ref}",
            otpcode=otpcode,
        )
    except MoolreError as exc:
        # An indeterminate error means the prompt may still have gone out, so we
        # leave the order awaiting rather than marking it failed.
        if exc.indeterminate:
            order.status = "awaiting_payment"
            tx.status = "unknown"
            tx.message = str(exc)
            db.session.commit()
            return True, f"Network issue, but the payment may still be in flight: {exc}"

        order.status = "failed"
        order.failure_reason = str(exc)
        tx.status = "failed"
        db.session.commit()
        return False, str(exc)

    if result["otp_required"]:
        order.status = "awaiting_otp"
        db.session.commit()
        return True, "This network requires an OTP. Enter the code sent to the phone."

    order.status = "awaiting_payment"
    db.session.commit()
    return True, "Payment prompt sent. Ask the customer to approve it with their MoMo PIN."


def start_link_payment(order, redirect_url=""):
    """Generate a hosted Moolre checkout page for this order."""
    if Config.SIMULATE:
        order.status = "awaiting_payment"
        order.payment_url = "https://example.invalid/simulated-checkout"
        db.session.commit()
        return True, order.payment_url

    try:
        data = moolre.generate_payment_link(
            amount=order.amount,
            externalref=order.external_ref,
            redirect=redirect_url,
            metadata={"order_id": order.id},
        )
    except MoolreError as exc:
        order.status = "failed"
        order.failure_reason = str(exc)
        db.session.commit()
        return False, str(exc)

    url = data.get("authorization_url")
    if not url:
        order.status = "failed"
        order.failure_reason = "Moolre did not return a checkout URL"
        db.session.commit()
        return False, order.failure_reason

    order.payment_url = url
    order.status = "awaiting_payment"
    db.session.add(Transaction(
        external_ref=order.external_ref,
        direction="in",
        channel="LINK",
        counterparty=order.customer_phone,
        counterparty_name=order.customer_name,
        amount=order.amount,
        currency=order.currency,
        status="pending",
        reference=f"Payment link for order {order.external_ref}",
    ))
    db.session.commit()
    return True, url


def apply_payment_result(external_ref, tx_status, *, transaction_id=None, amount=None,
                         value=None, payer=None, payer_name=None, note=""):
    """Single place where an order becomes paid or failed.

    Called by both the webhook and the manual status poll, so the two can never
    disagree. Idempotent — a repeated webhook will not double-apply.
    """
    order = Order.query.filter_by(external_ref=external_ref).first()
    tx = Transaction.query.filter_by(external_ref=external_ref).first()

    status_label = TX_STATUS.get(tx_status, "unknown")

    if tx:
        # Never walk a settled transaction backwards.
        if tx.status == "successful" and status_label != "successful":
            log.warning("Ignoring %s for already-successful %s", status_label, external_ref)
            return order
        tx.status = status_label
        if transaction_id:
            tx.moolre_transaction_id = transaction_id
        if value is not None:
            tx.value = value
        if amount is not None and tx.amount is None:
            tx.amount = amount
        if payer_name:
            tx.counterparty_name = payer_name
        if payer:
            tx.counterparty = payer

    if order and not (order.status == "paid" and status_label != "successful"):
        if status_label == "successful":
            order.status = "paid"
            order.paid_at = datetime.utcnow()
            if transaction_id:
                order.moolre_transaction_id = transaction_id
        elif status_label == "failed":
            order.status = "failed"
            order.failure_reason = note or "Payment failed or was declined"
        elif status_label == "pending":
            order.status = "awaiting_payment"

    db.session.commit()
    return order


def poll_order_status(order):
    """Ask Moolre directly what happened. The fallback for when a webhook never
    arrives — essential before your callback URL exists."""
    if Config.SIMULATE:
        return False, "Simulate mode: use 'Simulate callback' instead."

    try:
        data = moolre.transaction_status(external_ref=order.external_ref)
    except MoolreError as exc:
        return False, str(exc)

    raw_status = data.get("txstatus")
    try:
        tx_status = int(raw_status)
    except (TypeError, ValueError):
        return False, f"Unexpected txstatus from Moolre: {raw_status!r}"

    apply_payment_result(
        order.external_ref,
        tx_status,
        transaction_id=data.get("transactionid"),
        note="Resolved by manual status poll",
    )
    return True, f"Status: {TX_STATUS.get(tx_status, 'unknown')}"


def record_webhook(payload, source_ip, verified, note=""):
    data = payload.get("data", {}) if isinstance(payload, dict) else {}
    event = WebhookEvent(
        source_ip=source_ip,
        verified=verified,
        external_ref=data.get("externalref"),
        tx_status=str(data.get("txstatus")),
        payload=json.dumps(payload, indent=2)[:20000],
        note=note,
    )
    db.session.add(event)
    db.session.commit()
    return event
