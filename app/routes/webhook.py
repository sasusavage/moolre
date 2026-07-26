"""Moolre callback receiver.

This endpoint is public and it decides whether an order counts as paid, so the
secret check is what stands between you and anyone marking their own order paid.
"""
import hmac
import logging

from flask import Blueprint, request, jsonify

from app.config import Config
from app.services import payments

log = logging.getLogger(__name__)

webhook_bp = Blueprint("webhook", __name__)


@webhook_bp.route("/webhook/moolre", methods=["POST"])
def moolre_webhook():
    payload = request.get_json(silent=True) or {}
    data = payload.get("data", {}) if isinstance(payload, dict) else {}

    # Honour proxy headers so the logged IP is the caller, not Coolify's proxy.
    source_ip = (request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
                 or request.remote_addr or "")

    received_secret = data.get("secret", "")
    expected_secret = Config.MOOLRE_SECRET

    # compare_digest avoids leaking the secret through response timing.
    verified = bool(expected_secret) and hmac.compare_digest(
        str(received_secret), str(expected_secret))

    if not verified:
        reason = ("MOOLRE_SECRET is not configured on this server"
                  if not expected_secret else "secret mismatch")
        log.warning("Rejected webhook from %s: %s", source_ip, reason)
        payments.record_webhook(payload, source_ip, False, note=f"REJECTED — {reason}")
        # 200 with an explicit rejection: Moolre should not keep retrying a
        # request we will never accept, and we do not leak whether the ref exists.
        return jsonify({"status": 0, "message": "unverified"}), 200

    external_ref = data.get("externalref")
    if not external_ref:
        payments.record_webhook(payload, source_ip, True, note="No externalref in payload")
        return jsonify({"status": 0, "message": "missing externalref"}), 200

    try:
        tx_status = int(data.get("txstatus"))
    except (TypeError, ValueError):
        payments.record_webhook(payload, source_ip, True,
                                note=f"Unparseable txstatus: {data.get('txstatus')!r}")
        return jsonify({"status": 0, "message": "bad txstatus"}), 200

    order = payments.apply_payment_result(
        external_ref,
        tx_status,
        transaction_id=data.get("transactionid"),
        amount=data.get("amount"),
        value=data.get("value"),
        payer=data.get("payer"),
        payer_name=data.get("name"),
        note=payload.get("message") if isinstance(payload.get("message"), str) else "",
    )

    note = (f"Applied to order {order.external_ref} -> {order.status}"
            if order else f"No matching order for {external_ref}")
    payments.record_webhook(payload, source_ip, True, note=note)

    if order and order.status == "paid":
        _send_receipt(order)

    # Always 200 on an accepted callback so Moolre stops retrying.
    return jsonify({"status": 1, "message": "received"}), 200


def _send_receipt(order):
    """Best-effort SMS receipt. Never let a messaging failure break the webhook."""
    if Config.SIMULATE or not Config.MOOLRE_VAS_KEY:
        return

    from app.services import moolre
    from app.models import db, SmsLog

    ref = moolre.new_ref("RCPT")
    text = (f"Payment received: {order.currency} {order.amount}. "
            f"Order {order.external_ref}. Thank you!")

    try:
        moolre.send_sms([{"recipient": order.customer_phone, "message": text, "ref": ref}])
        db.session.add(SmsLog(ref=ref, recipient=order.customer_phone,
                              sender_id=Config.SMS_SENDER_ID, message=text, status="sent"))
        db.session.commit()
    except Exception as exc:
        log.warning("Receipt SMS failed for %s: %s", order.external_ref, exc)
        db.session.rollback()
