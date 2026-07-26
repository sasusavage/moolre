"""SMS, sender IDs, and WhatsApp.

Note on WhatsApp: unlike SMS you cannot send arbitrary text. Meta requires
pre-approved message templates for business-initiated conversations, and there
is a 24-hour customer service window during which free-form replies are allowed.
This module exposes template sending only, which is the part that works for
transactional use (receipts, order updates).
"""
from flask import Blueprint, render_template, request, redirect, url_for, flash

from app.config import Config, SMS_DELIVERY_STATUS
from app.models import db, SmsLog, Order
from app.services import moolre
from app.services.moolre import MoolreError

messaging_bp = Blueprint("messaging", __name__)


@messaging_bp.route("/")
def index():
    logs = SmsLog.query.order_by(SmsLog.created_at.desc()).limit(50).all()

    balance, error = None, None
    if Config.SIMULATE:
        error = "Simulate mode — no live SMS calls."
    elif not Config.MOOLRE_VAS_KEY:
        error = "MOOLRE_VAS_KEY is not set, so SMS calls will fail."
    else:
        try:
            balance = moolre.sms_balance()
        except MoolreError as exc:
            error = str(exc)

    return render_template("admin/messaging.html", logs=logs, balance=balance,
                           error=error, config=Config)


@messaging_bp.route("/send", methods=["POST"])
def send():
    """Send to one or many numbers. One API call handles the whole batch."""
    recipients_raw = (request.form.get("recipients") or "").strip()
    text = (request.form.get("message") or "").strip()
    sender_id = (request.form.get("senderid") or "").strip() or Config.SMS_SENDER_ID

    if not recipients_raw or not text:
        flash("Recipients and message are both required.", "error")
        return redirect(url_for("messaging.index"))

    numbers = [n.strip() for n in recipients_raw.replace("\n", ",").split(",") if n.strip()]
    if not numbers:
        flash("No valid recipient numbers found.", "error")
        return redirect(url_for("messaging.index"))

    messages, logs = [], []
    for number in numbers:
        # A unique ref per message is what makes delivery tracking possible.
        ref = moolre.new_ref("SMS")
        messages.append({"recipient": number, "message": text, "ref": ref})
        logs.append(SmsLog(ref=ref, recipient=number, sender_id=sender_id,
                           message=text, status="pending"))

    if Config.SIMULATE:
        for entry in logs:
            entry.status = "simulated"
        db.session.add_all(logs)
        db.session.commit()
        flash(f"Simulate mode: {len(logs)} message(s) logged, nothing sent.", "success")
        return redirect(url_for("messaging.index"))

    try:
        moolre.send_sms(messages, senderid=sender_id)
        for entry in logs:
            entry.status = "sent"
        db.session.add_all(logs)
        db.session.commit()
        flash(f"Submitted {len(messages)} message(s) to the network.", "success")
    except MoolreError as exc:
        for entry in logs:
            entry.status = "failed"
        db.session.add_all(logs)
        db.session.commit()
        flash(f"Send failed: {exc}", "error")

    return redirect(url_for("messaging.index"))


@messaging_bp.route("/refresh", methods=["POST"])
def refresh_status():
    """Poll delivery receipts for everything not yet in a final state."""
    pending = SmsLog.query.filter(SmsLog.status.in_(["pending", "sent"])).limit(50).all()
    if not pending:
        flash("Nothing pending to check.", "success")
        return redirect(url_for("messaging.index"))

    try:
        data = moolre.sms_delivery_status([entry.ref for entry in pending])
    except MoolreError as exc:
        flash(f"Status check failed: {exc}", "error")
        return redirect(url_for("messaging.index"))

    # Response shape varies; index whatever list of {ref,status} we get back.
    rows = data if isinstance(data, list) else data.get("messages", data.get("ref", []))
    by_ref = {}
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and row.get("ref"):
                by_ref[str(row["ref"])] = row.get("status")

    updated = 0
    for entry in pending:
        if entry.ref in by_ref:
            try:
                entry.status = SMS_DELIVERY_STATUS.get(int(by_ref[entry.ref]), "unknown")
            except (TypeError, ValueError):
                entry.status = "unknown"
            updated += 1

    db.session.commit()
    flash(f"Updated {updated} of {len(pending)} message(s).", "success")
    return redirect(url_for("messaging.index"))


@messaging_bp.route("/sender-id", methods=["POST"])
def sender_id():
    """Register a sender ID. It must be approved by the networks before it will
    deliver — allow a few working days."""
    name = (request.form.get("senderid") or "").strip()
    action = request.form.get("action", "create")

    if not name:
        flash("Enter a sender ID.", "error")
        return redirect(url_for("messaging.index"))

    try:
        if action == "status":
            data = moolre.sender_id_status(name)
            flash(f"Sender ID '{name}': {data}", "success")
        else:
            moolre.create_sender_id(name)
            flash(f"Sender ID '{name}' submitted for approval.", "success")
    except MoolreError as exc:
        flash(f"Failed: {exc}", "error")

    return redirect(url_for("messaging.index"))


@messaging_bp.route("/whatsapp")
def whatsapp():
    """Explains the template model and lists recent orders to message."""
    recent = Order.query.filter_by(status="paid") \
        .order_by(Order.paid_at.desc().nullslast()).limit(10).all()
    return render_template("admin/whatsapp.html", orders=recent, config=Config)
