"""Thin client over the Moolre REST API.

Every call goes through _post so auth, timeouts and error shape are handled once.
"""
import time
import uuid
import requests

from app.config import Config, PAYMENT_CHANNELS, TRANSFER_CHANNELS


class MoolreError(Exception):
    """Raised when Moolre returns status 0 or the call cannot be completed."""

    def __init__(self, message, code=None, indeterminate=False):
        super().__init__(message)
        self.message = message
        self.code = code
        # True when we genuinely do not know if the operation happened (timeout,
        # connection drop). Callers must NOT treat this as failure — they must
        # check status by externalref before retrying, or risk double-paying.
        self.indeterminate = indeterminate


def new_ref(prefix: str) -> str:
    """Generate a unique externalref. Moolre rejects duplicates, which is what
    makes this the idempotency key for a transaction."""
    return f"{prefix}_{int(time.time())}_{uuid.uuid4().hex[:8]}"


def _headers(key_type: str) -> dict:
    headers = {"Content-Type": "application/json"}

    if key_type == "private":
        headers["X-API-USER"] = Config.MOOLRE_USER
        headers["X-API-KEY"] = Config.MOOLRE_API_KEY
    elif key_type == "public":
        headers["X-API-USER"] = Config.MOOLRE_USER
        headers["X-API-PUBKEY"] = Config.MOOLRE_PUB_KEY
    elif key_type == "vas":
        headers["X-API-VASKEY"] = Config.MOOLRE_VAS_KEY
    else:
        raise ValueError(f"unknown key_type: {key_type}")

    return headers


def _post(path: str, payload: dict, key_type: str = "private", timeout: int = 30) -> dict:
    url = f"{Config.MOOLRE_BASE_URL}{path}"

    try:
        resp = requests.post(url, json=payload, headers=_headers(key_type), timeout=timeout)
    except requests.exceptions.Timeout:
        raise MoolreError(
            f"Request to {path} timed out after {timeout}s. The operation may still "
            "have succeeded — check status by externalref before retrying.",
            indeterminate=True,
        )
    except requests.exceptions.RequestException as exc:
        raise MoolreError(f"Could not reach Moolre: {exc}", indeterminate=True)

    try:
        body = resp.json()
    except ValueError:
        raise MoolreError(f"Moolre returned non-JSON (HTTP {resp.status_code}): {resp.text[:300]}")

    # status arrives as int or string depending on endpoint; normalise it.
    if str(body.get("status")) != "1":
        message = body.get("message")
        if isinstance(message, list):
            message = "; ".join(str(m) for m in message)
        raise MoolreError(message or "Moolre rejected the request", code=body.get("code"))

    return body


# ── Account ───────────────────────────────────────────────────────────────────

def account_balance() -> dict:
    body = _post("/open/account/status", {
        "type": 1,
        "accountnumber": Config.MOOLRE_ACCOUNT_ID,
    })
    return body.get("data", {})


def account_transactions(limit: int = 25, status: int = None) -> dict:
    payload = {
        "type": 2,
        "accountnumber": Config.MOOLRE_ACCOUNT_ID,
        "limit": limit,
    }
    if status is not None:
        payload["status"] = status
    return _post("/open/account/status", payload).get("data", {})


def account_update(callback: str = None, accountname: str = None, api: bool = None) -> dict:
    """Point your wallet's callback at this app. Run once after deploying."""
    payload = {"type": 1, "accountnumber": Config.MOOLRE_ACCOUNT_ID}
    if callback is not None:
        payload["callback"] = callback
    if accountname is not None:
        payload["accountname"] = accountname
    if api is not None:
        payload["api"] = api
    return _post("/open/account/update", payload).get("data", {})


# ── Collections (money in) ────────────────────────────────────────────────────

def request_payment(payer: str, amount, externalref: str, network: str = "MTN",
                    reference: str = "", otpcode: str = "", sessionid: str = "") -> dict:
    """Send a mobile money prompt to the customer's phone.

    Asynchronous: a success here means the PROMPT was delivered, not that you
    have been paid. The money is confirmed by the webhook (or a status poll).
    """
    channel = PAYMENT_CHANNELS.get(network.upper())
    if not channel:
        raise MoolreError(f"Unsupported payment network: {network}")

    payload = {
        "type": 1,
        "channel": channel,
        "currency": Config.CURRENCY,
        "payer": payer,
        "amount": str(amount),
        "externalref": externalref,
        "reference": reference or f"Payment {externalref}",
        "otpcode": otpcode,
        "sessionid": sessionid,
        "accountnumber": Config.MOOLRE_ACCOUNT_ID,
    }

    body = _post("/open/transact/payment", payload, key_type="public")
    data = body.get("data") or {}
    return {
        "code": body.get("code"),
        # TP14 means the network wants an OTP before it will show the prompt.
        "otp_required": body.get("code") == "TP14",
        "message": body.get("message"),
        "data": data,
    }


def transaction_status(external_ref: str = None, transaction_id: str = None,
                       key_type: str = "public") -> dict:
    """Check a transaction. Works for both collections and payouts."""
    if external_ref:
        idtype, ident = "1", external_ref
    elif transaction_id:
        idtype, ident = "2", transaction_id
    else:
        raise MoolreError("Provide external_ref or transaction_id")

    return _post("/open/transact/status", {
        "type": 1,
        "idtype": idtype,
        "id": ident,
        "accountnumber": Config.MOOLRE_ACCOUNT_ID,
    }, key_type=key_type).get("data", {})


def generate_payment_id(phone: str, name: str, externalref: str = "") -> dict:
    """Issue a customer a personal Payment ID. They dial *203*{id}# to pay you.

    Good for recurring billing — the customer keeps the same ID.
    """
    payload = {
        "type": 2,
        "phone": phone,
        "name": name,
        "currency": Config.CURRENCY,
        "accountnumber": Config.MOOLRE_ACCOUNT_ID,
    }
    if externalref:
        payload["externalref"] = externalref
    return _post("/open/account/generate", payload, key_type="public").get("data", {})


def generate_payment_link(amount, externalref: str, email: str = "",
                          redirect: str = "", reusable: int = 0, metadata: dict = None) -> dict:
    """Create a hosted checkout page (Web POS). Returns an authorization_url.

    This is the 'POS link' — you send it to a customer and Moolre hosts the
    payment page, so card/MoMo details never touch your server.
    """
    payload = {
        "type": 1,
        "amount": str(amount),
        "email": email,
        "externalref": externalref,
        "reusable": reusable,
        "currency": Config.CURRENCY,
        "accountnumber": Config.MOOLRE_ACCOUNT_ID,
        "metadata": metadata or {},
    }
    if Config.CALLBACK_BASE_URL:
        payload["callback"] = f"{Config.CALLBACK_BASE_URL}/webhook/moolre"
    if redirect:
        payload["redirect"] = redirect

    return _post("/embed/link", payload, key_type="public").get("data", {})


# ── Payouts (money out) ───────────────────────────────────────────────────────

def validate_recipient(receiver: str, network: str = "MTN", sublistid: str = "") -> str:
    """Return the registered name on a MoMo/bank account. Always call this
    before sending money — it is the only guard against a typo'd number."""
    channel = TRANSFER_CHANNELS.get(network.upper())
    if not channel:
        raise MoolreError(f"Unsupported transfer channel: {network}")

    data = _post("/open/transact/validate", {
        "type": 1,
        "receiver": receiver,
        "channel": channel,
        "sublistid": sublistid,
        "currency": Config.CURRENCY,
        "accountnumber": Config.MOOLRE_ACCOUNT_ID,
    }).get("data", "")

    return data if isinstance(data, str) else str(data)


def send_transfer(receiver: str, amount, externalref: str, network: str = "MTN",
                  sublistid: str = "", reference: str = "") -> dict:
    """Send money out of your wallet to a recipient."""
    channel = TRANSFER_CHANNELS.get(network.upper())
    if not channel:
        raise MoolreError(f"Unsupported transfer channel: {network}")

    return _post("/open/transact/transfer", {
        "type": 1,
        "channel": channel,
        "currency": Config.CURRENCY,
        "amount": str(amount),
        "receiver": receiver,
        "sublistid": sublistid,
        "externalref": externalref,
        "reference": reference or f"Payout {externalref}",
        "accountnumber": Config.MOOLRE_ACCOUNT_ID,
    }).get("data", {})


def list_banks(country: str = "gha") -> list:
    """Bank IDs for use as sublistid in bank transfers."""
    try:
        resp = requests.get(
            f"{Config.MOOLRE_BASE_URL}/open/transact/data",
            params={"country": country, "data": "banks"},
            timeout=15,
        )
        body = resp.json()
    except (requests.exceptions.RequestException, ValueError) as exc:
        raise MoolreError(f"Could not fetch banks: {exc}")

    data = body.get("data", [])
    return data if isinstance(data, list) else []


# ── SMS ───────────────────────────────────────────────────────────────────────

def send_sms(messages: list, senderid: str = None) -> dict:
    """messages: [{recipient, message, ref}, ...] — one call handles bulk.

    Every message needs a unique ref or you cannot track its delivery later.
    """
    return _post("/open/sms/send", {
        "type": 1,
        "senderid": senderid or Config.SMS_SENDER_ID,
        "messages": messages,
    }, key_type="vas").get("data", {})


def sms_delivery_status(refs: list) -> dict:
    return _post("/open/sms/query", {"type": 5, "ref": refs}, key_type="vas").get("data", {})


def sms_balance() -> dict:
    return _post("/open/sms/query", {"type": 2}, key_type="vas").get("data", {})


def create_sender_id(senderid: str) -> dict:
    return _post("/open/sms/query", {
        "type": 3,
        "senderids": [{"senderid": senderid}],
    }, key_type="vas").get("data", {})


def sender_id_status(senderid: str) -> dict:
    return _post("/open/sms/query", {"type": 1, "senderid": senderid},
                 key_type="vas").get("data", {})
