"""Bulk payouts — money out of your wallet to many recipients.

The two rules that matter here, both from the integration guide:
  1. Check the balance before starting a batch.
  2. A timeout is NOT a failure. Verify by externalref before ever retrying,
     or you will pay someone twice.
"""
import csv
import io
from decimal import Decimal, InvalidOperation

from flask import Blueprint, render_template, request, redirect, url_for, flash

from app.config import Config, TRANSFER_CHANNELS, guess_network
from app.models import db, PayoutBatch, PayoutItem, Transaction
from app.services import moolre
from app.services.moolre import MoolreError

payouts_bp = Blueprint("payouts", __name__)


@payouts_bp.route("/")
def index():
    batches = PayoutBatch.query.order_by(PayoutBatch.created_at.desc()).limit(50).all()
    return render_template("admin/payouts.html", batches=batches, config=Config,
                           networks=sorted(TRANSFER_CHANNELS.keys()))


@payouts_bp.route("/create", methods=["POST"])
def create_batch():
    """Build a batch from pasted CSV: name,phone,amount[,network]"""
    name = (request.form.get("name") or "Untitled batch").strip()
    raw = (request.form.get("recipients") or "").strip()

    if not raw:
        flash("Paste at least one recipient row.", "error")
        return redirect(url_for("payouts.index"))

    batch = PayoutBatch(name=name, status="draft")
    db.session.add(batch)
    db.session.flush()

    total = Decimal("0")
    skipped = []

    for line_no, row in enumerate(csv.reader(io.StringIO(raw)), start=1):
        cells = [c.strip() for c in row if c.strip()]
        if len(cells) < 3:
            if cells:
                skipped.append(f"line {line_no}: needs name,phone,amount")
            continue

        recipient_name, phone, amount_raw = cells[0], cells[1], cells[2]
        network = cells[3].upper() if len(cells) > 3 else guess_network(phone)

        if network not in TRANSFER_CHANNELS:
            skipped.append(f"line {line_no}: unknown network '{network}'")
            continue

        try:
            amount = Decimal(amount_raw)
        except InvalidOperation:
            skipped.append(f"line {line_no}: '{amount_raw}' is not a number")
            continue

        if amount <= 0:
            skipped.append(f"line {line_no}: amount must be positive")
            continue

        db.session.add(PayoutItem(
            batch_id=batch.id,
            external_ref=moolre.new_ref("PAYOUT"),
            recipient_name=recipient_name,
            recipient_phone=phone,
            network=network,
            amount=amount,
            status="pending",
        ))
        total += amount

    batch.total_amount = total
    db.session.commit()

    if skipped:
        flash("Skipped rows — " + "; ".join(skipped[:5]), "error")
    flash(f"Batch '{batch.name}' created: {len(batch.items)} recipients, "
          f"{Config.CURRENCY} {total}.", "success")
    return redirect(url_for("payouts.detail", batch_id=batch.id))


@payouts_bp.route("/<int:batch_id>")
def detail(batch_id):
    batch = PayoutBatch.query.get_or_404(batch_id)
    return render_template("admin/payout_detail.html", batch=batch, config=Config)


@payouts_bp.route("/<int:batch_id>/validate", methods=["POST"])
def validate_batch(batch_id):
    """Look up the real registered name on every recipient number.

    Do this before paying: it is the only way to catch a wrong number, and the
    returned name is what you compare against who you think you are paying.
    """
    batch = PayoutBatch.query.get_or_404(batch_id)

    if Config.SIMULATE:
        for item in batch.items:
            item.validated_name = f"SIMULATED {item.recipient_name.upper()}"
        db.session.commit()
        flash("Simulate mode: names filled in with placeholders.", "success")
        return redirect(url_for("payouts.detail", batch_id=batch_id))

    checked, failed = 0, 0
    for item in batch.items:
        try:
            item.validated_name = moolre.validate_recipient(
                item.recipient_phone, network=item.network)
            checked += 1
        except MoolreError as exc:
            item.validated_name = None
            item.message = f"Validation failed: {exc}"
            failed += 1

    db.session.commit()
    flash(f"Validated {checked} recipient(s); {failed} could not be resolved. "
          "Check each name matches before running the batch.", "success")
    return redirect(url_for("payouts.detail", batch_id=batch_id))


@payouts_bp.route("/<int:batch_id>/run", methods=["POST"])
def run_batch(batch_id):
    batch = PayoutBatch.query.get_or_404(batch_id)

    pending = [i for i in batch.items if i.status in ("pending", "failed")]
    if not pending:
        flash("Nothing left to pay in this batch.", "error")
        return redirect(url_for("payouts.detail", batch_id=batch_id))

    # Rule 1: never start a batch you cannot cover.
    if not Config.SIMULATE:
        try:
            balance = Decimal(str(moolre.account_balance().get("balance", "0")))
        except (MoolreError, InvalidOperation) as exc:
            flash(f"Could not confirm wallet balance, so the batch was not run: {exc}", "error")
            return redirect(url_for("payouts.detail", batch_id=batch_id))

        required = sum(Decimal(str(i.amount)) for i in pending)
        if balance < required:
            flash(f"Insufficient balance. Have {balance}, need {required}. Batch not run.",
                  "error")
            return redirect(url_for("payouts.detail", batch_id=batch_id))

    batch.status = "running"
    db.session.commit()

    sent = unknown = failed = 0

    for item in pending:
        if Config.SIMULATE:
            item.status = "successful"
            item.message = "Simulated payout"
            sent += 1
            continue

        try:
            data = moolre.send_transfer(
                receiver=item.recipient_phone,
                amount=item.amount,
                externalref=item.external_ref,
                network=item.network,
                reference=f"Payout to {item.recipient_name}",
            )
            raw_status = data.get("txstatus")
            status_map = {1: "successful", 0: "pending", 2: "failed", 3: "unknown"}
            try:
                item.status = status_map.get(int(raw_status), "unknown")
            except (TypeError, ValueError):
                item.status = "unknown"

            item.moolre_transaction_id = data.get("transactionid")
            item.message = data.get("receivername") or ""
            sent += 1

        except MoolreError as exc:
            # Rule 2: an indeterminate error must never be recorded as failed,
            # or a retry would double-pay this person.
            if exc.indeterminate:
                item.status = "unknown"
                item.message = f"{exc} — verify by status check before retrying."
                unknown += 1
            else:
                item.status = "failed"
                item.message = str(exc)
                failed += 1

        db.session.add(Transaction(
            external_ref=item.external_ref,
            direction="out",
            channel=item.network,
            counterparty=item.recipient_phone,
            counterparty_name=item.validated_name or item.recipient_name,
            amount=item.amount,
            currency=Config.CURRENCY,
            status=item.status,
            moolre_transaction_id=item.moolre_transaction_id,
            reference=f"Payout to {item.recipient_name}",
        ))
        db.session.commit()

    batch.status = "complete"
    db.session.commit()

    message = f"Batch run: {sent} submitted, {failed} failed."
    if unknown:
        message += (f" {unknown} returned an UNKNOWN result — check their status "
                    "before retrying, do not re-send blindly.")
    flash(message, "success")
    return redirect(url_for("payouts.detail", batch_id=batch_id))


@payouts_bp.route("/item/<int:item_id>/check", methods=["POST"])
def check_item(item_id):
    """Resolve one payout by externalref — the correct move after a timeout."""
    item = db.session.get(PayoutItem, item_id)
    if not item:
        flash("That payout item no longer exists.", "error")
        return redirect(url_for("payouts.index"))

    try:
        data = moolre.transaction_status(external_ref=item.external_ref, key_type="private")
    except MoolreError as exc:
        flash(f"Status check failed: {exc}", "error")
        return redirect(url_for("payouts.detail", batch_id=item.batch_id))

    status_map = {1: "successful", 0: "pending", 2: "failed", 3: "unknown"}
    try:
        item.status = status_map.get(int(data.get("txstatus")), "unknown")
    except (TypeError, ValueError):
        item.status = "unknown"

    item.moolre_transaction_id = data.get("transactionid") or item.moolre_transaction_id

    tx = Transaction.query.filter_by(external_ref=item.external_ref).first()
    if tx:
        tx.status = item.status

    db.session.commit()
    flash(f"{item.recipient_name}: {item.status}", "success")
    return redirect(url_for("payouts.detail", batch_id=item.batch_id))
