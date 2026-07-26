import logging

from flask import Flask

from app.config import Config
from app.models import db, Product


def normalise_db_url(url: str) -> str:
    """SQLAlchemy needs postgresql://, but hosts hand out postgres://."""
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    return url


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "dev-only-no-auth-in-this-demo"

    if not Config.DATABASE_URL:
        raise RuntimeError(
            "DATABASE_URL is not set. Copy .env.example to .env and fill it in, "
            "or set it in your Coolify environment panel."
        )

    app.config["SQLALCHEMY_DATABASE_URI"] = normalise_db_url(Config.DATABASE_URL)
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    # Cheap connections go stale on managed Postgres; recycle before they do.
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True, "pool_recycle": 280}

    db.init_app(app)

    from app.routes.shop import shop_bp
    from app.routes.admin import admin_bp
    from app.routes.webhook import webhook_bp
    from app.routes.payouts import payouts_bp
    from app.routes.messaging import messaging_bp
    from app.routes.ussd import ussd_bp

    app.register_blueprint(shop_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(webhook_bp)
    app.register_blueprint(payouts_bp, url_prefix="/admin/payouts")
    app.register_blueprint(messaging_bp, url_prefix="/admin/messaging")
    app.register_blueprint(ussd_bp)

    with app.app_context():
        db.create_all()
        seed_products()

    logging.basicConfig(level=logging.INFO)
    return app


def seed_products():
    """Dummy catalogue, inserted once so checkout has something to sell."""
    if Product.query.count() > 0:
        return

    # Prices deliberately kept between 1 and 5 so a small wallet balance can
    # cover many real test transactions.
    demo = [
        ("Sachet Water", "Chilled, straight from the fridge.", 1.00, "💧"),
        ("Meat Pie", "Hot, flaky, freshly baked.", 2.00, "🥟"),
        ("Bottled Coke", "500ml, ice cold.", 3.00, "🥤"),
        ("Waakye Pack", "Rice and beans with shito and egg.", 4.00, "🍚"),
        ("Jollof Rice Combo", "Jollof with grilled chicken and salad.", 5.00, "🍛"),
    ]

    for name, description, price, emoji in demo:
        db.session.add(Product(name=name, description=description,
                               price=price, image_emoji=emoji))
    db.session.commit()
