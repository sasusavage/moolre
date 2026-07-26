# Moolre Sandbox

A working test environment for learning how Moolre's payment business actually
operates before integrating it into anything real. Dummy storefront, mobile
money collections, payouts, SMS, USSD, and an admin dashboard that shows every
step of the flow.

Built against [`moolre-api-integration-guide.md`](moolre-api-integration-guide.md),
which stays in this repo as the endpoint reference.

---

## The one thing to understand first

**Mobile money collection is asynchronous.** This shapes everything else.

```
  You                        Moolre                    Customer
   |                            |                          |
   |-- request_payment() ------>|                          |
   |                            |-- PIN prompt ----------->|
   |<-- "prompt sent" ----------|                          |
   |                            |                          |
   |   (order is NOT paid yet — it is 'awaiting_payment')  |
   |                            |                          |
   |                            |<-- enters PIN -----------|
   |<-- POST /webhook/moolre ---|                          |
   |                            |                          |
   |   NOW the order is paid.                              |
```

The response to your payment request only tells you the prompt was delivered.
The money is confirmed by the **webhook**, seconds to minutes later. If you mark
an order paid on the first response, you will ship goods nobody paid for.

Two consequences worth internalising:

1. **You need a public HTTPS callback URL** for this to work properly. Before
   you have one, use *Poll Moolre by externalref* or *Simulate a callback* on
   the admin order page.
2. **`externalref` is the thread that ties everything together.** You generate
   it, Moolre echoes it back in the webhook, and you use it to look up a
   transaction later. It is also your idempotency key — Moolre rejects
   duplicates, which is what stops a retry from charging twice.

---

## Quick start

```bash
cp .env.example .env      # then fill in DATABASE_URL and your Moolre keys
pip install -r requirements.txt
python wsgi.py            # http://localhost:8000
```

No credentials yet? Set `SIMULATE=true` in `.env`. Nothing is charged and no
real API calls are made, but you can walk the entire lifecycle end to end.

There is no login. This is a sandbox — see [Security](#security) before you put
it on a public URL.

---

## What each page teaches you

| Page | What it shows |
|---|---|
| `/` | Storefront. Buy a dummy product with a MoMo prompt or a hosted link. |
| `/admin/` | Orders, revenue, wallet balance, webhook count at a glance. |
| `/admin/orders/<ref>` | **The most useful page.** One order's full lifecycle: transaction rows, every webhook received, poll and simulate buttons. |
| `/admin/transactions` | Every money movement, with the fee Moolre took on each. |
| `/admin/webhooks` | Raw callback payloads — verified and rejected. |
| `/admin/wallet` | Live balance, and where you register your callback URL. |
| `/admin/payouts/` | Bulk disbursements: validate names, check balance, run batch. |
| `/admin/messaging/` | SMS, sender IDs, delivery receipts. |
| `/admin/tools` | Payment links and Payment IDs — the two "POS" methods. |
| `/admin/ussd` | Interactive USSD simulator. Walk the offline menu in a browser. |

---

## Money in: three ways to collect

**1. Payment prompt** (`/open/transact/payment`) — you know the customer's
number and push a PIN request to their phone. Used by the storefront. Best when
the customer is in front of you or on your site.

**2. Payment link / Web POS** (`/embed/link`) — Moolre hosts the checkout page
and returns a URL. Send it by WhatsApp or SMS, or use it as a button. Best when
you don't want payment details touching your server, or you have no backend.
Links can be single-use or reusable (reusable suits donations or a fixed-price
item).

**3. Payment ID** (`/open/account/generate`) — a permanent code tied to one
customer. They dial `*203*{id}#` and pay whenever, **no internet needed**. Best
for recurring billing: rent, school fees, subscriptions, or a customer with a
feature phone. This is the one people underestimate — it is how a large share of
Ghanaian commerce actually works.

## Money out: payouts

Two rules, both learned expensively by other people:

**Check the balance before running a batch.** A batch that runs dry halfway
leaves you reconciling partial payments by hand.

**A timeout is not a failure.** If a transfer times out, the money may well have
gone. The code marks these `unknown`, never `failed`, and the UI refuses to
quietly retry them. Resolve by `externalref` with the *Check* button first.
Blind retries are how you pay someone twice.

Always **validate recipient names** before paying. Moolre returns the name
registered on the number; the batch page flags a mismatch against who you
*think* you are paying. A mistyped digit is a real stranger who keeps your money.

---

## How billing works

Moolre takes a fee out of each collection. The webhook carries both figures:

- `amount` — what the customer was charged
- `value` — what actually landed in your wallet

The difference is the fee, shown in the Fee column on the Transactions page.

**Settlement is separate from collection.** Money accumulates in your Moolre
wallet, then moves to your bank or MoMo account on the wallet's schedule —
instant, or daily at 4pm. Payouts you trigger come out of that same wallet
balance, which is why a batch checks the balance first.

---

## SMS and WhatsApp

**SMS** is straightforward: one API call sends to one recipient or thousands.
Every message needs a unique `ref` — it is the only way to ask later whether it
reached the handset. Sender IDs (the name recipients see) must be registered and
**approved by the networks first**; until then the API accepts your messages and
the network silently drops them.

**WhatsApp is not SMS with a different transport.** Meta controls it:

- Business-initiated messages must use **pre-approved templates**
- Free-form replies are only allowed within **24 hours** of a customer messaging you
- Billing is **per conversation**, and marketing templates cost more than utility ones

Practical upshot: keep receipts on SMS, use WhatsApp utility templates for order
updates, and put a payment link inside the template so WhatsApp becomes a
storefront for people who never visit a website. The `/admin/messaging/whatsapp`
page explains the model; the send call slots in beside `send_sms()` in
[`app/services/moolre.py`](app/services/moolre.py) once your sender is approved.

---

## USSD

The offline channel. Customer dials `*203*{ext}#`, Moolre POSTs each keypress to
your callback, you reply with the next screen. Two hard constraints:

- **Respond in under 2 seconds.** Never call a payment API while the customer
  waits — the session times out. This app fires payments on a background thread.
- **End the session before triggering a payment prompt.** Networks will not show
  a MoMo PIN prompt while a USSD session is open. The last screen closes the
  session; the prompt arrives a moment later.

Try it at `/admin/ussd` without a real shortcode.

---

## Deploying to Coolify

1. Push this repo, point Coolify at it. It builds from the `Dockerfile`.
2. Set environment variables in Coolify's panel — **not** in a committed file:

   ```
   DATABASE_URL       your Postgres URL
   MOOLRE_USER        your username
   MOOLRE_API_KEY     private key   (account + transfers)
   MOOLRE_PUB_KEY     public key    (payments)
   MOOLRE_VAS_KEY     VAS key       (SMS)
   MOOLRE_ACCOUNT_ID  wallet number
   MOOLRE_SECRET      wallet secret (webhook verification)
   CALLBACK_BASE_URL  https://your-app.example   (no trailing slash)
   SIMULATE           false
   ```

3. Deploy, then take the assigned URL and set `CALLBACK_BASE_URL` to it.
4. Open `/admin/wallet` and register the callback:
   `https://your-app.example/webhook/moolre`
5. Place a small real order (there is a 1-pesewa test product) and watch it
   arrive on `/admin/webhooks`.

Health check for Coolify: `GET /admin/health` — returns 503 if the database is
unreachable, and lists any missing credentials.

Tables are created automatically on first boot.

---

## Security

**This app has no authentication.** That is deliberate for a sandbox, but it
means:

- Anyone reaching `/admin` can trigger real payouts and read every transaction.
- Restrict it in Coolify (IP allowlist or basic auth at the proxy) before
  putting real credentials behind a public URL.

**The webhook is the exception — it *is* hardened.** `/webhook/moolre` is public
by necessity, and it decides whether an order counts as paid. Every callback is
checked against `MOOLRE_SECRET` using a constant-time comparison before a single
field is trusted. Rejected payloads are logged, not applied. Verified behaviour:

- forged secret → order stays unpaid
- genuine callback → order marked paid
- late "failed" after success → ignored, no backwards state walk
- replayed callback → idempotent, applied once

If `MOOLRE_SECRET` is unset, **every** webhook is rejected — that is intentional.
An unset secret must never mean "trust everything".

**Never commit a filled-in `.env`.** It is gitignored. If a database URL or API
key has ever been pasted into a chat, an issue, or a commit, rotate it.

---

## Project layout

```
wsgi.py                     entry point
app/
  config.py                 env loading, channel codes, status maps
  models.py                 Postgres tables
  services/
    moolre.py               API client — auth, timeouts, error shape
    payments.py             order lifecycle state machine
  routes/
    shop.py                 storefront + checkout
    webhook.py              callback receiver (secret verification)
    admin.py                dashboard, orders, wallet, tools
    payouts.py              bulk disbursements
    messaging.py            SMS + WhatsApp
    ussd.py                 USSD menu handler
  templates/                Jinja templates
```

### Two things the code centralises deliberately

**Channel codes differ between collections and payouts for the same network.**
MTN is `13` when collecting but `1` when paying out. Both maps live in
[`app/config.py`](app/config.py) so the two can never be confused at a call site.

**All payment results funnel through one function.** `apply_payment_result()` in
[`app/services/payments.py`](app/services/payments.py) is the only place an order
becomes paid or failed, whether the news arrives by webhook or by status poll.
That is what makes the idempotency and no-backwards-walk guarantees hold.
