"""Postgres models. The transaction log is the point of this project — every
Moolre interaction is recorded here so you can watch the flow happen.
"""
from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Product(db.Model):
    __tablename__ = "products"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    price = db.Column(db.Numeric(12, 2), nullable=False)
    image_emoji = db.Column(db.String(16), default="📦")
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True)
    # externalref is our idempotency key and the thread tying an order to Moolre.
    external_ref = db.Column(db.String(120), unique=True, nullable=False, index=True)

    customer_name = db.Column(db.String(200), default="")
    customer_phone = db.Column(db.String(40), nullable=False)
    network = db.Column(db.String(20), default="MTN")

    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(8), default="GHS")

    # pending -> awaiting_payment -> paid | failed
    status = db.Column(db.String(30), default="pending", index=True)
    # How it was paid: prompt (USSD push), link (hosted POS), payment_id (*203*..#)
    method = db.Column(db.String(30), default="prompt")

    moolre_transaction_id = db.Column(db.String(80))
    payment_url = db.Column(db.Text)          # for link-based checkout
    failure_reason = db.Column(db.Text)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    paid_at = db.Column(db.DateTime)

    items = db.relationship("OrderItem", backref="order", cascade="all, delete-orphan")

    @property
    def is_settled(self):
        return self.status in ("paid", "failed")


class OrderItem(db.Model):
    __tablename__ = "order_items"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"))
    product_name = db.Column(db.String(200))   # denormalised: keeps history if product changes
    unit_price = db.Column(db.Numeric(12, 2))
    quantity = db.Column(db.Integer, default=1)


class Transaction(db.Model):
    """Append-only log of every money movement, in or out."""
    __tablename__ = "transactions"

    id = db.Column(db.Integer, primary_key=True)
    external_ref = db.Column(db.String(120), index=True)
    direction = db.Column(db.String(10))       # 'in' (collection) | 'out' (payout)
    channel = db.Column(db.String(30))         # MTN / TELECEL / AT / BANK

    counterparty = db.Column(db.String(80))    # payer or recipient phone
    counterparty_name = db.Column(db.String(200))

    amount = db.Column(db.Numeric(12, 2))
    value = db.Column(db.Numeric(12, 2))       # net credited after Moolre fees
    currency = db.Column(db.String(8), default="GHS")

    status = db.Column(db.String(30), default="pending", index=True)
    moolre_transaction_id = db.Column(db.String(80))
    reference = db.Column(db.Text)

    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    @property
    def fee(self):
        """What Moolre took. Only meaningful once value is known."""
        if self.amount is not None and self.value is not None:
            return self.amount - self.value
        return None


class WebhookEvent(db.Model):
    """Raw record of every callback received. Keeping the untouched payload is
    what lets you debug an integration after the fact."""
    __tablename__ = "webhook_events"

    id = db.Column(db.Integer, primary_key=True)
    received_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    source_ip = db.Column(db.String(64))
    verified = db.Column(db.Boolean, default=False)   # did the secret match?
    external_ref = db.Column(db.String(120), index=True)
    tx_status = db.Column(db.String(20))
    payload = db.Column(db.Text)                      # full JSON as received
    note = db.Column(db.Text)                         # what we did with it


class PayoutBatch(db.Model):
    __tablename__ = "payout_batches"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), default="")
    status = db.Column(db.String(30), default="draft")  # draft/running/complete
    total_amount = db.Column(db.Numeric(12, 2), default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    items = db.relationship("PayoutItem", backref="batch", cascade="all, delete-orphan")


class PayoutItem(db.Model):
    __tablename__ = "payout_items"

    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("payout_batches.id"), nullable=False)
    external_ref = db.Column(db.String(120), unique=True, index=True)

    recipient_name = db.Column(db.String(200))
    validated_name = db.Column(db.String(200))   # name Moolre returned — compare before paying
    recipient_phone = db.Column(db.String(40))
    network = db.Column(db.String(20), default="MTN")
    amount = db.Column(db.Numeric(12, 2))

    # 'unknown' is deliberate and important: a timed-out payout is NOT a failure.
    status = db.Column(db.String(30), default="pending")
    moolre_transaction_id = db.Column(db.String(80))
    message = db.Column(db.Text)


class SmsLog(db.Model):
    __tablename__ = "sms_logs"

    id = db.Column(db.Integer, primary_key=True)
    ref = db.Column(db.String(120), unique=True, index=True)
    recipient = db.Column(db.String(40))
    sender_id = db.Column(db.String(40))
    message = db.Column(db.Text)
    status = db.Column(db.String(30), default="pending")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class UssdSession(db.Model):
    """USSD state. In production this belongs in Redis — sessions live ~60s and
    this table will grow fast — but Postgres keeps the demo inspectable."""
    __tablename__ = "ussd_sessions"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.String(120), unique=True, index=True)
    msisdn = db.Column(db.String(40))
    stage = db.Column(db.String(60), default="MENU")
    context = db.Column(db.Text, default="{}")   # JSON blob of collected input
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
