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

    demo = [
        ("Jollof Rice Combo", "Party jollof with grilled chicken and salad.", 45.00, "🍛"),
        ("Bag of Sachet Water", "Pack of 30. Chilled on request.", 8.50, "💧"),
        ("Ankara Shirt", "Hand-sewn, medium fit, assorted prints.", 180.00, "👕"),
        ("Phone Airtime Top-up", "Instant credit to any Ghanaian network.", 20.00, "📱"),
        ("Shea Butter Tub", "Raw unrefined, 500g, from Tamale.", 65.00, "🧴"),
        ("Test Item (1 pesewa)", "Cheapest possible real transaction for testing.", 0.01, "🧪"),
    ]

    for name, description, price, emoji in demo:
        db.session.add(Product(name=name, description=description,
                               price=price, image_emoji=emoji))
    db.session.commit()
