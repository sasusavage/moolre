"""Customer-facing storefront and checkout."""
from flask import Blueprint, render_template, request, redirect, url_for, flash

from app.config import Config, guess_network, PAYMENT_CHANNELS
from app.models import db, Product, Order
from app.services import payments

shop_bp = Blueprint("shop", __name__)


@shop_bp.route("/")
def index():
    products = Product.query.filter_by(active=True).order_by(Product.id).all()
    return render_template("shop.html", products=products, config=Config,
                           networks=sorted(PAYMENT_CHANNELS.keys()))


@shop_bp.route("/checkout", methods=["POST"])
def checkout():
    product_id = request.form.get("product_id", type=int)
    quantity = max(1, request.form.get("quantity", default=1, type=int))
    phone = (request.form.get("phone") or "").strip()
    name = (request.form.get("name") or "").strip()
    network = request.form.get("network") or ""
    method = request.form.get("method") or "prompt"

    product = db.session.get(Product, product_id)
    if not product:
        flash("That product no longer exists.", "error")
        return redirect(url_for("shop.index"))

    if not phone:
        flash("A phone number is required to charge a mobile money account.", "error")
        return redirect(url_for("shop.index"))

    if not network:
        network = guess_network(phone)

    order = payments.create_order(name, phone, network, [(product, quantity)], method=method)

    if method == "link":
        ok, result = payments.start_link_payment(
            order, redirect_url=url_for("shop.order_status",
                                        external_ref=order.external_ref, _external=True))
        if ok:
            return redirect(result)
        flash(f"Could not create payment link: {result}", "error")
    else:
        ok, message = payments.start_prompt_payment(order)
        flash(message, "success" if ok else "error")

    return redirect(url_for("shop.order_status", external_ref=order.external_ref))


@shop_bp.route("/order/<external_ref>")
def order_status(external_ref):
    order = Order.query.filter_by(external_ref=external_ref).first_or_404()
    return render_template("order_status.html", order=order, config=Config)


@shop_bp.route("/order/<external_ref>/otp", methods=["POST"])
def submit_otp(external_ref):
    """Some networks return TP14 — resubmit the same payment with the OTP."""
    order = Order.query.filter_by(external_ref=external_ref).first_or_404()
    otp = (request.form.get("otp") or "").strip()

    if not otp:
        flash("Enter the OTP sent to the phone.", "error")
        return redirect(url_for("shop.order_status", external_ref=external_ref))

    ok, message = payments.start_prompt_payment(order, otpcode=otp)
    flash(message, "success" if ok else "error")
    return redirect(url_for("shop.order_status", external_ref=external_ref))


@shop_bp.route("/order/<external_ref>/refresh", methods=["POST"])
def refresh_status(external_ref):
    """Manual poll — the fallback when no webhook has arrived yet."""
    order = Order.query.filter_by(external_ref=external_ref).first_or_404()
    ok, message = payments.poll_order_status(order)
    flash(message, "success" if ok else "error")
    return redirect(url_for("shop.order_status", external_ref=external_ref))
