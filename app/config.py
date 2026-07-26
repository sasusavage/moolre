"""Configuration loaded from environment. Nothing secret is hardcoded here."""
import os
from dotenv import load_dotenv

load_dotenv()


def _clean(value: str) -> str:
    """Strip whitespace and surrounding quotes that sneak in via panel-pasted env vars."""
    if value is None:
        return ""
    return value.strip().strip('"').strip("'")


class Config:
    # ── Moolre credentials ────────────────────────────────────────────────────
    MOOLRE_USER = _clean(os.getenv("MOOLRE_USER"))
    MOOLRE_API_KEY = _clean(os.getenv("MOOLRE_API_KEY"))      # private — account/transfer
    MOOLRE_PUB_KEY = _clean(os.getenv("MOOLRE_PUB_KEY"))      # public  — payments
    MOOLRE_VAS_KEY = _clean(os.getenv("MOOLRE_VAS_KEY"))      # VAS     — SMS
    MOOLRE_ACCOUNT_ID = _clean(os.getenv("MOOLRE_ACCOUNT_ID"))  # your wallet number
    MOOLRE_SECRET = _clean(os.getenv("MOOLRE_SECRET"))          # webhook verification

    MOOLRE_BASE_URL = _clean(os.getenv("MOOLRE_BASE_URL")) or "https://api.moolre.com"

    # ── App ───────────────────────────────────────────────────────────────────
    DATABASE_URL = _clean(os.getenv("DATABASE_URL"))
    CALLBACK_BASE_URL = _clean(os.getenv("CALLBACK_BASE_URL"))  # set to your Coolify URL
    CURRENCY = _clean(os.getenv("CURRENCY")) or "GHS"
    SMS_SENDER_ID = _clean(os.getenv("SMS_SENDER_ID")) or "Moolre"
    PORT = int(os.getenv("PORT", "8000"))

    # Off by default: when true, no real Moolre calls are made. Lets you click
    # through the whole payment lifecycle before credentials exist.
    SIMULATE = _clean(os.getenv("SIMULATE")).lower() in ("1", "true", "yes")

    @classmethod
    def missing_credentials(cls) -> list:
        """Which required Moolre values are absent. Surfaced in the admin UI."""
        required = {
            "MOOLRE_USER": cls.MOOLRE_USER,
            "MOOLRE_API_KEY": cls.MOOLRE_API_KEY,
            "MOOLRE_PUB_KEY": cls.MOOLRE_PUB_KEY,
            "MOOLRE_ACCOUNT_ID": cls.MOOLRE_ACCOUNT_ID,
            "MOOLRE_SECRET": cls.MOOLRE_SECRET,
        }
        return [name for name, value in required.items() if not value]


# ── Channel codes ─────────────────────────────────────────────────────────────
# These differ between collections and payouts for the SAME network. MTN is 13
# when collecting but 1 when paying out. Keeping them in one place so the two
# are never confused at a call site.

PAYMENT_CHANNELS = {          # money IN  (/open/transact/payment)
    "MTN": "13",
    "TELECEL": "6",
    "AT": "7",
}

TRANSFER_CHANNELS = {         # money OUT (/open/transact/transfer)
    "MTN": "1",
    "TELECEL": "6",
    "AT": "7",
    "BANK": "2",
}

# ── Status codes ──────────────────────────────────────────────────────────────
TX_STATUS = {
    0: "pending",
    1: "successful",
    2: "failed",
    3: "unknown",
}

SMS_DELIVERY_STATUS = {
    0: "pending",
    1: "sent_to_network",
    2: "delivered",
    3: "failed",
}

# USSD network codes are yet another numbering — from the USSD callback payload.
USSD_NETWORKS = {3: "MTN", 5: "AT", 6: "TELECEL"}


def guess_network(phone: str) -> str:
    """Best-effort Ghanaian network detection from a phone number prefix.

    Convenience for the demo only. In production, let the customer choose or use
    a proper HLR lookup — prefixes get reassigned and ported numbers will be wrong.
    """
    digits = "".join(c for c in (phone or "") if c.isdigit())
    if digits.startswith("233"):
        digits = "0" + digits[3:]
    prefix = digits[:3]

    if prefix in ("024", "054", "055", "059", "025", "053"):
        return "MTN"
    if prefix in ("020", "050"):
        return "TELECEL"
    if prefix in ("027", "057", "026", "056"):
        return "AT"
    return "MTN"
