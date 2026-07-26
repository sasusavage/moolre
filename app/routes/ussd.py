"""USSD menu handler — the offline channel (*203*ext#).

Two hard constraints shape this code:
  1. You must respond in under 2 seconds. Never call a payment API inline —
     kick it to a background thread and answer immediately.
  2. End the session (reply: false) BEFORE triggering a payment prompt. Mobile
     networks will not display a MoMo prompt while a USSD session is still open.
"""
import json
import logging
import threading

from flask import Blueprint, request, jsonify, render_template, current_app

from app.config import Config, USSD_NETWORKS, guess_network
from app.models import db, UssdSession, Product, Order
from app.services import payments

log = logging.getLogger(__name__)

ussd_bp = Blueprint("ussd", __name__)


def _get_session(session_id, msisdn):
    session = UssdSession.query.filter_by(session_id=session_id).first()
    if not session:
        session = UssdSession(session_id=session_id, msisdn=msisdn, stage="MENU")
        db.session.add(session)
        db.session.commit()
    return session


def _context(session):
    try:
        return json.loads(session.context or "{}")
    except ValueError:
        return {}


def _respond(message, keep_open):
    """Moolre expects {message, reply}. reply=False ends the session."""
    return jsonify({"message": message[:160], "reply": keep_open})


def _menu_products():
    return Product.query.filter_by(active=True).order_by(Product.id).limit(5).all()


@ussd_bp.route("/ussd/callback", methods=["POST"])
def ussd_callback():
    body = request.get_json(silent=True) or {}
    session_id = body.get("sessionId")
    msisdn = body.get("msisdn", "")
    message = (body.get("message") or "").strip()
    is_new = bool(body.get("new"))
    network_code = body.get("network")

    if not session_id:
        return _respond("Invalid session.", False)

    session = _get_session(session_id, msisdn)

    if is_new:
        session.stage = "MENU"
        session.context = "{}"
        db.session.commit()

        lines = ["Moolre Demo Shop"]
        for index, product in enumerate(_menu_products(), start=1):
            lines.append(f"{index}. {product.name[:18]} {product.price}")
        return _respond("\n".join(lines), True)

    if session.stage == "MENU":
        products = _menu_products()
        try:
            choice = int(message)
        except ValueError:
            choice = 0

        if not 1 <= choice <= len(products):
            return _respond("Invalid option. Dial again to restart.", False)

        product = products[choice - 1]
        context = {"product_id": product.id}
        session.context = json.dumps(context)
        session.stage = "CONFIRM"
        db.session.commit()

        return _respond(f"{product.name}\n{Config.CURRENCY} {product.price}\n"
                        "1. Confirm & pay\n2. Cancel", True)

    if session.stage == "CONFIRM":
        if message != "1":
            session.stage = "DONE"
            db.session.commit()
            return _respond("Cancelled. Thank you.", False)

        context = _context(session)
        product = db.session.get(Product, context.get("product_id"))
        if not product:
            return _respond("That item is unavailable. Dial again.", False)

        network = USSD_NETWORKS.get(network_code) or guess_network(msisdn)
        order = payments.create_order(
            customer_name=f"USSD {msisdn}",
            customer_phone=msisdn,
            network=network,
            cart=[(product, 1)],
            method="ussd",
        )

        session.stage = "DONE"
        db.session.commit()

        # Fire the prompt AFTER we return, in a thread — constraint 1 and 2 both.
        threading.Thread(
            target=_trigger_payment_async,
            args=(current_app._get_current_object(), order.id),
            daemon=True,
        ).start()

        return _respond(f"Approve the {Config.CURRENCY} {product.price} prompt "
                        "on your phone to complete payment.", False)

    return _respond("Session ended. Please dial again.", False)


def _trigger_payment_async(app, order_id):
    """Runs after the USSD response has been sent, in its own app context."""
    with app.app_context():
        order = db.session.get(Order, order_id)
        if not order:
            return
        try:
            payments.start_prompt_payment(order)
        except Exception as exc:
            log.warning("USSD payment trigger failed for order %s: %s", order_id, exc)


@ussd_bp.route("/admin/ussd")
def ussd_simulator():
    """Browser simulator so you can walk the menu without a real shortcode."""
    sessions = UssdSession.query.order_by(UssdSession.updated_at.desc()).limit(20).all()
    return render_template("admin/ussd.html", sessions=sessions, config=Config)
