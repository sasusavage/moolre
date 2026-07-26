# Moolre API Integration Guide

> Base URL: `https://api.moolre.com`  
> All APIs use REST principles, HTTPS only, JSON request/response bodies.

---

## Table of Contents

1. [Overview & Authentication](#1-overview--authentication)
2. [Standard Response Format](#2-standard-response-format)
3. [Account API](#3-account-api)
4. [Transfer API](#4-transfer-api)
5. [Payment API](#5-payment-api)
6. [SMS API](#6-sms-api)
7. [USSD API](#7-ussd-api)
8. [Miscellaneous / Data API](#8-miscellaneous--data-api)
9. [Webhooks](#9-webhooks)
10. [Use Cases & Examples](#10-use-cases--examples)

---

## 1. Overview & Authentication

### Getting Your API Keys

1. Sign up / log in at [https://app.moolre.com](https://app.moolre.com)
2. Complete your profile including ID verification
3. Go to **Profile Picture → Edit Profile → Security → API Key**
4. Generate your API Key

> **Warning:** API Keys are shown only once. Regenerating or changing your password invalidates the previous Private Key. The Public Key stays valid for 5 years.

### Key Types

| Header | Key Type | Used For |
|---|---|---|
| `X-API-USER` | Your username | All requests |
| `X-API-KEY` | Private API Key | Account, Transfer APIs |
| `X-API-PUBKEY` | Public API Key | Payment APIs (safe for client-side) |
| `X-API-VASKEY` | VAS Key | SMS API only |

### Prerequisites Before Using the API

- [ ] Sign up and create a GHS or NGN wallet
- [ ] Wait for wallet activation by the Moolre team
- [ ] Complete phone, email, and ID verification
- [ ] Create your wallet at **Wallets → Create Wallet**
- [ ] Configure wallet settings at **Wallets → Wallet Settings**

---

## 2. Standard Response Format

Every API response follows this structure:

```json
{
  "status": 1,
  "code": "SMS01",
  "message": "Success",
  "data": { ... },
  "go": null
}
```

| Field | Type | Description |
|---|---|---|
| `status` | Integer | `1` = Success, `0` = Failure |
| `code` | String | Unique identifier for the response type |
| `message` | String / Array | Human-readable description |
| `data` | String / Array / Object | The response payload |
| `go` | String / Array | Navigation hints |

---

## 3. Account API

### 3.1 Create Account

**POST** `https://api.moolre.com/open/account/create`

Creates a business sub-account/wallet on the platform.

**Headers**

```
X-API-USER: your_username
X-API-KEY: your_api_key
Content-Type: application/json
```

**Request Body**

```json
{
  "type": 1,
  "currency": "GHS",
  "accountname": "My Business LTD",
  "api": false,
  "callback": "https://yoursite.com/webhook",
  "settlement": {
    "currency": "GHS",
    "frequency": "2",
    "channel": "1",
    "recipient": "0246798090",
    "sublist": "300303"
  }
}
```

| Field | Required | Description |
|---|---|---|
| `type` | Yes | Must be `1` |
| `currency` | Yes | e.g., `GHS`, `NGN` |
| `accountname` | Yes | Registered business name |
| `api` | No | Allow API transactions (default: `false`) |
| `callback` | No | Webhook URL for transaction callbacks |
| `settlement` | No | Auto-settlement configuration |

**Settlement Object Fields**

| Field | Description |
|---|---|
| `currency` | Settlement currency |
| `frequency` | `1` = Instant, `2` = Daily @ 4pm |
| `channel` | `1` = Mobile Money, `2` = Bank Transfer |
| `recipient` | Phone or bank account number |
| `sublist` | Bank ID (required if channel is `2`) |

**Success Response**

```json
{
  "status": "1",
  "code": "WC02",
  "message": ["Wallet Created Successfully"],
  "data": {
    "accountnumber": "100000157291",
    "accountname": "My Business LTD",
    "paymentid": "0757291",
    "api": 0,
    "callback": "",
    "settlement": {},
    "secret": "cf2a797f-c8d8-470c-a736-6f5f78ae1d86"
  }
}
```

> **Save the `secret` field** — it is used to verify webhook callbacks from Moolre.

---

### 3.2 Update Account

**POST** `https://api.moolre.com/open/account/update`

Updates an existing account's name, API setting, callback URL, or settlement config.

**Request Body**

```json
{
  "type": 1,
  "accountnumber": "100000157257",
  "accountname": "My Business PLC",
  "api": false,
  "callback": "https://yoursite.com/webhook",
  "settlement": {
    "currency": "GHS",
    "frequency": "1",
    "channel": "1",
    "recipient": "0246798090",
    "sublist": "300303"
  }
}
```

| Field | Required | Description |
|---|---|---|
| `type` | Yes | Must be `1` |
| `accountnumber` | Yes | The account number to update |

---

### 3.3 Account Status (Balance & Config)

**POST** `https://api.moolre.com/open/account/status`

Returns wallet balance and configuration details.

**Request Body**

```json
{
  "type": 1,
  "accountnumber": "100000157291"
}
```

**Response `data` fields:** `balance`, `accountname`, `callback`

---

### 3.4 List Transactions

**POST** `https://api.moolre.com/open/account/status`

Returns a paginated, filterable list of transactions for an account.

**Request Body**

```json
{
  "type": 2,
  "accountnumber": "100000157291",
  "startdate": "2024-02-25 01:28:07",
  "enddate": "2026-02-25 01:28:07",
  "startid": 0,
  "endid": 0,
  "limit": 10,
  "status": 1
}
```

| Field | Description |
|---|---|
| `type` | Must be `2` |
| `startdate` / `enddate` | Date range filter (format: `YYYY-MM-DD HH:MM:SS`) |
| `limit` | Max records per page (default: 2) |
| `status` | Filter: `1` = Successful, `0` = Pending, `2` = Failed |

**Response `data` fields:** `txcount`, `transactions[]`

Each transaction: `txstatus`, `txtype`, `payer`, `payee`, `transactionid`, `amount`, `ts`

---

## 4. Transfer API

### 4.1 Validate Account Name (Recommended First Step)

**POST** `https://api.moolre.com/open/transact/validate`

Confirms the name registered on a Mobile Money or Bank account before sending money.

> Always validate before transferring, especially for third-party-initiated payments. Show the initiator the recipient's name for confirmation.

**Request Body**

```json
{
  "type": 1,
  "receiver": "0244000001",
  "channel": "1",
  "sublistid": "",
  "currency": "GHS",
  "accountnumber": "100000157291"
}
```

| Channel Code | Network |
|---|---|
| `1` | MTN Mobile Money |
| `6` | Telecel |
| `7` | AirtelTigo (AT) |
| `2` | Instant Bank Transfer |

**Response:** `data` field contains the account holder's name as a string.

---

### 4.2 Initiate Transfer

**POST** `https://api.moolre.com/open/transact/transfer`

Sends money from your wallet to a recipient's mobile money or bank account.

> **Never assume failure.** Only consider a transfer failed if `txstatus` is `2`. A timeout or error on your side does not mean the transfer did not go through.

**Request Body**

```json
{
  "type": 1,
  "channel": "1",
  "currency": "GHS",
  "amount": "50.00",
  "receiver": "0244000001",
  "sublistid": "",
  "externalref": "YOUR_UNIQUE_ORDER_ID",
  "reference": "Payment for invoice #123",
  "accountnumber": "100000157291"
}
```

| Field | Required | Description |
|---|---|---|
| `type` | Yes | Must be `1` |
| `channel` | Yes | See channel codes above |
| `currency` | Yes | `GHS` or `NGN` |
| `amount` | Yes | Amount to transfer |
| `receiver` | Yes | Recipient phone or bank account number |
| `sublistid` | No | Bank ID (required for bank transfers) |
| `externalref` | Yes | Your unique ID — used for idempotency and status checks |
| `reference` | No | Memo/note for the transfer |
| `accountnumber` | Yes | Your Moolre wallet number |

**Response `data` fields:** `txstatus`, `transactionid`, `externalref`, `receivername`, `amount`

**txstatus values:** `1` = Successful, `0` = Pending, `2` = Failed, `3` = Unknown

---

### 4.3 Transfer Status

**POST** `https://api.moolre.com/open/transact/status`

Check the final status of a transfer using your `externalref` or Moolre's `transactionid`.

**Request Body**

```json
{
  "type": 1,
  "idtype": "1",
  "id": "YOUR_UNIQUE_ORDER_ID",
  "accountnumber": "100000157291"
}
```

| `idtype` | Meaning |
|---|---|
| `1` | Use your `externalref` |
| `2` | Use Moolre's generated `transactionid` |

**Response `data` fields:** `txstatus`, `transactionid`, `externalref`, `ts`

---

## 5. Payment API

Payments collect money from customers (inbound). Transfers send money out (outbound).

### 5.1 Initiate Payment

**POST** `https://api.moolre.com/open/transact/payment`

Sends a USSD payment prompt to a customer's phone requesting them to approve a payment with their PIN.

> Uses `X-API-PUBKEY` (public key), not the private key — safe to use from backend and some client-side contexts.

**Request Body**

```json
{
  "type": 1,
  "channel": "13",
  "currency": "GHS",
  "payer": "233244000001",
  "amount": "25.00",
  "externalref": "ORDER_1234567890",
  "reference": "Payment for Order #123",
  "otpcode": "",
  "sessionid": "",
  "accountnumber": "100000157291"
}
```

| Channel Code | Network |
|---|---|
| `13` | MTN |
| `6` | Telecel |
| `7` | AirtelTigo (AT) |

| Field | Required | Description |
|---|---|---|
| `otpcode` | No | OTP if required (response code `TP14`) |
| `sessionid` | No | From a USSD session to skip OTP |

**Key Response Codes**

| Code | Meaning |
|---|---|
| `TP14` | OTP required — ask user for OTP and resubmit |
| `TR099` | Payment prompt sent — await webhook |

---

### 5.2 Generate Payment ID

**POST** `https://api.moolre.com/open/account/generate`

Generates a unique Payment ID for a customer. They can dial `*203*{paymentid}#` to pay you. Useful for recurring or subscription payments.

**Request Body**

```json
{
  "type": 2,
  "phone": "+233267606822",
  "name": "Customer Name or Unique ID",
  "currency": "GHS",
  "externalref": "OPTIONAL_REF",
  "accountnumber": "100000157291"
}
```

**Response `data` fields:** `paymentid`, `name`, `qrcode`

---

### 5.3 Generate Payment Link

**POST** `https://api.moolre.com/embed/link`

Generates a hosted payment page URL (Web POS). Embed in your website or redirect customers to it.

**Request Body**

```json
{
  "type": 1,
  "amount": "100.00",
  "email": "business@example.com",
  "externalref": "ORDER_001",
  "callback": "https://yoursite.com/webhook",
  "redirect": "https://yoursite.com/thank-you",
  "reusable": 0,
  "currency": "GHS",
  "accountnumber": "100000157291",
  "metadata": {}
}
```

| `reusable` | Meaning |
|---|---|
| `0` | Single-use link |
| `1` | Reusable link |

**Response `data` fields:** `authorization_url`, `reference`

---

### 5.4 Payment Status

**POST** `https://api.moolre.com/open/transact/status`

Same endpoint as Transfer Status. Can use `X-API-PUBKEY` instead of private key.

---

## 6. SMS API

Uses a separate `X-API-VASKEY` authentication header.

### 6.1 Send SMS (POST)

**POST** `https://api.moolre.com/open/sms/send`

Send single or bulk SMS messages. Supports personalized messages per recipient.

**Request Body**

```json
{
  "type": 1,
  "senderid": "MyBrand",
  "messages": [
    {
      "recipient": "233244000001",
      "message": "Your OTP is 123456. Do not share.",
      "ref": "OTP_1234567890"
    },
    {
      "recipient": "233244000002",
      "message": "Hello Ama, your order has shipped!",
      "ref": "SHIP_1234567891"
    }
  ]
}
```

**Headers**

```
X-API-VASKEY: your_vas_key
Content-Type: application/json
```

> Always include a unique `ref` per message for delivery tracking. Sender IDs must be registered and approved before use.

---

### 6.2 Send SMS (GET)

**GET** `https://api.moolre.com/open/sms/send`

```
?type=1&senderid=MyBrand&recipient=233244000001&message=Hello+World
```

Max 160 characters per message.

---

### 6.3 SMS Delivery Status

**POST** `https://api.moolre.com/open/sms/query`

Check delivery status for one or more messages by their `ref` IDs.

**Request Body**

```json
{
  "type": 5,
  "ref": ["OTP_1234567890", "SHIP_1234567891"]
}
```

**Delivery Status Codes**

| Code | Meaning |
|---|---|
| `0` | Unknown / Pending |
| `1` | Sent to Network |
| `2` | Delivered to Handset |
| `3` | Failed / Undelivered |

---

### 6.4 Create Sender ID

**POST** `https://api.moolre.com/open/sms/query`

```json
{
  "type": 3,
  "senderids": [
    { "senderid": "MyBrand" }
  ]
}
```

Sender IDs must be approved before use.

---

### 6.5 Sender ID Status

**POST** `https://api.moolre.com/open/sms/query`

```json
{
  "type": 1,
  "senderid": "MyBrand"
}
```

---

### 6.6 SMS Account Balance

**POST** `https://api.moolre.com/open/sms/query`

```json
{
  "type": 2
}
```

**Response `data` fields:** `balance` (remaining SMS credits)

---

## 7. USSD API

Build interactive offline menus accessible via shortcodes like `*203#`. No internet required for end users.

### How It Works

1. User dials your shortcode (e.g., `*203*101#`)
2. Moolre POSTs a request to your configured callback URL
3. Your server responds with a menu and whether to continue the session

### Request from Moolre to Your Server

```json
{
  "sessionId": "3-17074657982460137",
  "new": true,
  "msisdn": "233241235993",
  "network": 3,
  "message": "",
  "extension": "109",
  "data": "11005"
}
```

| Field | Description |
|---|---|
| `sessionId` | Unique session identifier — use this to track state |
| `new` | `true` if this is the first message in the session |
| `msisdn` | Customer's phone number |
| `network` | `3` = MTN, `5` = AT, `6` = Telecel |
| `message` | The user's input/reply |
| `extension` | Your assigned USSD code |
| `data` | Extra data if user dialled `*203*109*11005#` → `data = 11005` |

### Your Response to Moolre

```json
{
  "message": "Welcome!\n1. Check Balance\n2. Transfer",
  "reply": true
}
```

| Field | Description |
|---|---|
| `message` | Text shown to the user (keep under 160 chars) |
| `reply` | `true` = keep session open, `false` = end session |

### USSD Tips

- Response time must be **under 2 seconds** (sessions time out in 30–60 seconds)
- Use `sessionId` as a key in Redis/DB to store session state
- Implement "Press 9 for more" for long lists (manual pagination)
- End the session (`reply: false`) before triggering payment prompts — payment prompts may not appear while a USSD session is still active

---

## 8. Miscellaneous / Data API

### Get Supported Banks

**GET** `https://api.moolre.com/open/transact/data`

```
?country=gha&data=banks
```

| Parameter | Values |
|---|---|
| `country` | `gha` (Ghana), `nga` (Nigeria) |
| `data` | `banks` |

Returns a list of banks and their IDs — use the bank ID as `sublistid` in transfer/validation requests.

---

## 9. Webhooks

Configure your callback URL when creating or updating your wallet. Moolre sends a POST to your URL when transactions occur.

### Webhook Payload

```json
{
  "status": 1,
  "code": "P01",
  "message": "Transaction Successful",
  "data": {
    "txstatus": 1,
    "payer": "233250130550",
    "terminalid": "",
    "accountnumber": "420500413146",
    "name": "NanNaaki",
    "amount": "15.21",
    "value": "15.21",
    "transactionid": "32712684",
    "externalref": "ORDER_001",
    "thirdpartyref": "48149622075",
    "secret": "c80b20ce-f229-41a4-b7e1-eb5cd1655bbe",
    "ts": "2024-11-27 21:11:29"
  },
  "go": null
}
```

| Field | Description |
|---|---|
| `txstatus` | `1` = Successful, `0` = Pending, `2` = Failed |
| `payer` | Customer's phone number |
| `accountnumber` | Your wallet that received the funds |
| `amount` | Amount specified |
| `value` | Actual amount credited (after fees) |
| `transactionid` | Moolre's unique transaction ID |
| `externalref` | Your unique reference you passed when initiating |
| `secret` | Match this against your wallet `secret` to verify authenticity |

### Verifying Webhook Authenticity

```python
def verify_webhook(payload, your_secret):
    return payload["data"]["secret"] == your_secret
```

Always verify the `secret` field before processing. Respond with HTTP `200` to acknowledge receipt.

---

## 10. Use Cases & Examples

> All examples use Python with the `requests` library. For Flask webhook handlers, install with: `pip install requests flask`

### E-Commerce Checkout

```python
import requests
import time
import os

def initiate_checkout(customer_phone, amount):
    response = requests.post(
        "https://api.moolre.com/open/transact/payment",
        json={
            "type": 1,
            "channel": "13",  # MTN
            "currency": "GHS",
            "amount": amount,
            "payer": customer_phone,
            "externalref": f"ORDER_{int(time.time())}",
            "accountnumber": os.getenv("MOOLRE_ACCOUNT_ID")
        },
        headers={
            "X-API-USER": os.getenv("MOOLRE_USER"),
            "X-API-PUBKEY": os.getenv("MOOLRE_PUB_KEY"),
            "Content-Type": "application/json"
        }
    )
    data = response.json()
    if data.get("code") == "TP14":
        return {"status": "otp_required"}
    elif data.get("code") == "TR099":
        return {"status": "pending", "msg": "Prompt sent to customer"}
    return data
```

---

### USSD State Machine

Uses Flask as the web server. In-memory `sessions` dict stores state — use Redis in production.

```python
import requests
import os
from flask import Flask, request, jsonify

app = Flask(__name__)

# In-memory session store — use Redis in production
sessions = {}

@app.route('/ussd/callback', methods=['POST'])
def ussd_callback():
    body = request.get_json()
    session_id = body.get('sessionId')
    msisdn     = body.get('msisdn')
    message    = body.get('message', '').strip()
    is_new     = body.get('new', False)

    # New session — show main menu
    if is_new:
        sessions[session_id] = {'stage': 'MENU'}
        return jsonify({
            'message': 'Welcome to Moolre Bank\n1. Check Balance\n2. Transfer Money',
            'reply': True
        })

    session = sessions.get(session_id, {'stage': 'MENU'})
    stage   = session.get('stage')

    if stage == 'MENU':
        if message == '1':
            return jsonify({'message': 'Your balance is GHS 50.00', 'reply': False})
        elif message == '2':
            session['stage'] = 'TRANSFER_AMOUNT'
            sessions[session_id] = session
            return jsonify({'message': 'Enter amount to transfer:', 'reply': True})
        else:
            return jsonify({'message': 'Invalid option.\n1. Balance\n2. Transfer', 'reply': True})

    elif stage == 'TRANSFER_AMOUNT':
        session['amount'] = message
        session['stage']  = 'TRANSFER_RECIPIENT'
        sessions[session_id] = session
        return jsonify({'message': 'Enter recipient phone number:', 'reply': True})

    elif stage == 'TRANSFER_RECIPIENT':
        amount = session.get('amount')
        return jsonify({
            'message': f'Transfer of GHS {amount} to {message} initiated.',
            'reply': False
        })

    return jsonify({'message': 'Session expired. Please dial again.', 'reply': False})

if __name__ == '__main__':
    app.run(port=5000)
```

---

### Voting System — USSD + Payment

Combines USSD menus with payment prompts for a paid voting flow. The USSD session must end **before** the payment prompt appears — mobile networks block prompts while USSD is still active.

```python
import requests
import threading
import time
import os
from flask import Flask, request, jsonify

app = Flask(__name__)

CONTESTANTS = {
    '1': {'name': 'Kwame', 'id': 'C_001'},
    '2': {'name': 'Ama',   'id': 'C_002'}
}

# Step 1: Handle USSD — show menu, capture selection, end session
@app.route('/ussd/callback', methods=['POST'])
def ussd_callback():
    body        = request.get_json()
    msisdn      = body.get('msisdn')
    message     = body.get('message', '').strip()
    is_new      = body.get('new', False)

    if is_new:
        return jsonify({
            'message': 'Reality Star 2025\n1. Vote for Kwame\n2. Vote for Ama',
            'reply': True
        })

    contestant = CONTESTANTS.get(message)

    if contestant:
        # Trigger payment in a background thread so USSD response returns immediately
        thread = threading.Thread(target=initiate_vote_payment, args=(msisdn, contestant))
        thread.daemon = True
        thread.start()

        return jsonify({
            'message': f"You selected {contestant['name']}. Please authorize the GHS 2.00 payment prompt sent to your phone.",
            'reply': False  # End USSD session so payment prompt can appear
        })

    return jsonify({'message': 'Invalid option. Try again.', 'reply': False})


# Step 2: Trigger Mobile Money payment prompt (runs in background thread)
def initiate_vote_payment(phone_number, contestant):
    try:
        requests.post(
            'https://api.moolre.com/open/transact/payment',
            json={
                'type': 1,
                'channel': '13',  # MTN — detect network dynamically in production
                'currency': 'GHS',
                'amount': 2.00,
                'payer': phone_number,
                'externalref': f"VOTE_{contestant['id']}_{int(time.time())}",  # Embed contestant ID
                'reference': f"Vote for {contestant['name']}",
                'accountnumber': os.getenv('MOOLRE_ACCOUNT_ID')
            },
            headers={
                'X-API-USER': os.getenv('MOOLRE_USER'),
                'X-API-PUBKEY': os.getenv('MOOLRE_PUB_KEY'),
                'Content-Type': 'application/json'
            }
        )
    except Exception as e:
        print(f"Payment trigger failed: {e}")


# Step 3: Count vote on payment confirmation webhook
@app.route('/webhook/moolre', methods=['POST'])
def moolre_webhook():
    body = request.get_json()
    data = body.get('data', {})

    tx_status   = data.get('txstatus')
    external_ref = data.get('externalref', '')
    amount      = float(data.get('amount', 0))

    if tx_status == 1:
        # Extract contestant ID from: VOTE_{CONTESTANT_ID}_{TIMESTAMP}
        parts = external_ref.split('_')
        if len(parts) >= 2 and parts[0] == 'VOTE':
            contestant_id = parts[1]
            votes = int(amount // 2.00)  # Higher amount = more votes
            print(f"Recorded {votes} vote(s) for Contestant {contestant_id}")
            # TODO: db.votes.increment(contestant_id, votes)

    return '', 200
```

> The `externalref` carries metadata (contestant ID) through the async payment flow so the webhook knows who to credit the vote to.

---

### Bulk Payouts

Always check your wallet balance first, then loop through recipients with a unique `externalref` per person.

```python
import requests
import time
import os

HEADERS = {
    'X-API-USER': os.getenv('MOOLRE_USER'),
    'X-API-KEY': os.getenv('MOOLRE_API_KEY'),
    'Content-Type': 'application/json'
}

def bulk_payout(recipients):
    # 1. Check balance before starting
    balance_res = requests.post(
        'https://api.moolre.com/open/account/status',
        json={'type': 1, 'accountnumber': os.getenv('MOOLRE_ACCOUNT_ID')},
        headers=HEADERS
    )
    balance = float(balance_res.json()['data']['balance'])
    total_required = sum(r['amount'] for r in recipients)

    if balance < total_required:
        raise Exception(f"Insufficient balance. Have: {balance}, Need: {total_required}")

    # 2. Process each recipient one by one
    for person in recipients:
        try:
            transfer_res = requests.post(
                'https://api.moolre.com/open/transact/transfer',
                json={
                    'type': 1,
                    'channel': '1',  # MTN — adjust per recipient
                    'currency': 'GHS',
                    'amount': person['amount'],
                    'receiver': person['phone'],
                    'externalref': f"PAY_{person['id']}_{int(time.time())}",  # Must be unique per tx
                    'reference': f"Payout to {person['name']}",
                    'accountnumber': os.getenv('MOOLRE_ACCOUNT_ID')
                },
                headers=HEADERS
            )
            print(f"Paid {person['name']}: {transfer_res.json().get('message')}")

        except Exception as e:
            # On timeout: DO NOT retry — check status first using externalref
            print(f"Transfer to {person['name']} failed or timed out: {e}")


# Example usage
if __name__ == '__main__':
    recipients = [
        {'id': 'EMP001', 'name': 'Kwame', 'phone': '233244000001', 'amount': 500.00},
        {'id': 'EMP002', 'name': 'Ama',   'phone': '233244000002', 'amount': 450.00},
    ]
    bulk_payout(recipients)
```

**Bulk Payout Rules:**
- Check balance before starting the batch
- Never assume timeout = failure — use **Transfer Status** with your `externalref` to verify
- `externalref` must be unique per transaction — Moolre blocks duplicate `externalref` to prevent double payments

---

### Agency Banking — Onboard & Auto-Settle

```python
import requests
import os

def onboard_agent(full_name, bank_account, bank_id):
    headers = {
        'X-API-USER': os.getenv('MOOLRE_USER'),
        'X-API-KEY': os.getenv('MOOLRE_API_KEY'),
        'Content-Type': 'application/json'
    }

    # 1. KYC — validate the bank account name matches the agent's name
    val_res = requests.post(
        'https://api.moolre.com/open/transact/validate',
        json={
            'type': 1,
            'receiver': bank_account,
            'channel': '2',         # Bank Transfer
            'sublistid': bank_id,
            'currency': 'GHS',
            'accountnumber': os.getenv('MOOLRE_MASTER_WALLET')
        },
        headers=headers
    )
    returned_name = val_res.json().get('data', '')
    if full_name.upper() not in returned_name.upper():
        raise Exception('KYC failed: bank account name does not match agent name')

    print("KYC passed. Creating wallet...")

    # 2. Create sub-wallet with automatic daily settlement to agent's bank
    wallet_res = requests.post(
        'https://api.moolre.com/open/account/create',
        json={
            'type': 1,
            'currency': 'GHS',
            'accountname': f'Agent - {full_name}',
            'api': True,
            'callback': 'https://myapp.com/webhook/agent',
            'settlement': {
                'currency': 'GHS',
                'frequency': '2',       # Daily @ 4pm
                'channel': '2',         # Settle to bank
                'recipient': bank_account,
                'sublist': bank_id
            }
        },
        headers=headers
    )
    result = wallet_res.json()['data']
    return {
        'success': True,
        'agent_id': result['paymentid'],
        'account_number': result['accountnumber'],
        'secret': result['secret']
    }
```

---

### OTP / Transactional SMS

```python
import requests
import time
import os

def send_otp(phone_number, otp_code):
    response = requests.post(
        'https://api.moolre.com/open/sms/send',
        json={
            'type': 1,
            'senderid': 'MyBrand',  # Must be a registered and approved Sender ID
            'messages': [
                {
                    'recipient': phone_number,
                    'message': f'Your verification code is {otp_code}. Do not share this code.',
                    'ref': f'OTP_{int(time.time())}'  # Unique ref for delivery tracking
                }
            ]
        },
        headers={
            'X-API-VASKEY': os.getenv('MOOLRE_VAS_KEY'),
            'Content-Type': 'application/json'
        }
    )
    return response.json()


def send_bulk_sms(users):
    """
    users = [{'phone': '233244000001', 'name': 'Kwame'}, ...]
    """
    messages = [
        {
            'recipient': user['phone'],
            'message': f"Hello {user['name']}, our end-of-year sale starts tomorrow! 50% off everything.",
            'ref': f"BULK_{int(time.time())}_{user['phone']}"
        }
        for user in users
    ]

    response = requests.post(
        'https://api.moolre.com/open/sms/send',
        json={
            'type': 1,
            'senderid': 'MyBrand',
            'messages': messages
        },
        headers={
            'X-API-VASKEY': os.getenv('MOOLRE_VAS_KEY'),
            'Content-Type': 'application/json'
        }
    )
    return response.json()
```

---

## Environment Variables Reference

```env
MOOLRE_USER=your_username
MOOLRE_API_KEY=your_private_key
MOOLRE_PUB_KEY=your_public_key
MOOLRE_VAS_KEY=your_vas_key
MOOLRE_ACCOUNT_ID=your_wallet_account_number
MOOLRE_SECRET=your_wallet_secret
```

---

## Support

- Email: hello@moolre.com
- Dashboard: https://app.moolre.com
- WhatsApp Forum & Microsoft Teams community available
