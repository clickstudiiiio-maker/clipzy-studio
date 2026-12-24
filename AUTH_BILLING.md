# Clipzy Studio — Real Login / Credits / Razorpay / Rewarded Ads

Creator: **Hariom Shakhya**

Ye system **real** hai: password scrypt hashing, HttpOnly signed sessions, SQLite/Postgres ledger,
Razorpay se real order creation + HMAC signature + payment capture verification, aur rate-limited
rewarded-ad credit callback. Koi fake "pay button", fake ad timer ya demo balance nahi hai.

> **Free studio** hamesha bina login aur bina watermark ke unlimited chalega.
> Account optional hai — isme credits, plan history aur activity ledger milta hai.
> **Credits expire nahi hote** aur **cancel anytime** (ek-time credit packs; auto-renew nahi).

## 1) Permanent accounts (IMPORTANT on Render free)

Render free tier par filesystem **ephemeral** hai: restart/redeploy par local SQLite file delete ho sakti hai.
Accounts permanent rakhne ke liye free **Neon PostgreSQL** use karo:

1. https://neon.tech par free account banao → ek project + database `clipzy` banao.
2. Connection string copy karo (`postgresql://user:pass@ep-....neon.tech/clipzy?sslmode=require`).
3. Render dashboard → Environment → `DATABASE_URL` add karo.
4. `requirements.txt` me `psycopg2-binary` pehle se hai; restart par tables auto-create ho jayengi.

Local testing ke liye kuch nahi karna: `CLIPZY_DB` default `$TMPDIR/clipzy-studio-data/clipzy.sqlite3` hai.

## 2) Razorpay activate karna

1. https://dashboard.razorpay.com par **Live** (ya Test) account banao → KYC complete karo.
2. Settings → API Keys → **Generate Key ID / Key Secret**.
3. Settings → Webhooks → **Add Webhook**:
   - Webhook URL: `https://clipzy-studio-bxp9.onrender.com/api/billing/webhook`
   - Events: `payment.captured`, `order.paid`, `payment.failed`
   - Webhook secret copy karo.
4. Render Environment me ye 3 vars set karo:

| Variable | Value |
|---|---|
| `CLIPZY_RAZORPAY_KEY_ID` | `rzp_live_...` ya `rzp_test_...` |
| `CLIPZY_RAZORPAY_SECRET` | API secret |
| `CLIPZY_RAZORPAY_WEBHOOK_SECRET` | Webhook secret |

5. Manual Re-deploy karo. Account modal me **Buy credits** buttons active ho jayenge.

### Exact plans (configurable in `accounts.py` → `PLANS`)
| Plan | Price | Credits |
|---|---:|---:|
| Explorer | ₹25 | 400 |
| Explorer 3× | ₹55 | 1,200 |
| Starter 10× | ₹250 | 4,000 |

### Payment flow (real, server-verified)
1. `POST /api/billing/order {"plan":"explorer"}` → server Razorpay `/v1/orders` call karta hai.
2. Browser me official `checkout.js` checkout khulta hai.
3. `POST /api/billing/verify` → `HMAC_SHA256(order_id|payment_id, secret)` verify +
   Razorpay `/v1/payments/<id>` se `status=captured` aur amount match check.
4. `/api/billing/webhook` → `X-Razorpay-Signature` verify, **`order_paid()` idempotent** (double-credit nahi).
5. Ledger me entry + plan update.

## 3) Rewarded ads (4 ads = 80 credits)

Ad network (AdSense / AdMob / apna ad partner) se reward callback aane par server-signed token bhejo:

```python
import time, hmac, hashlib
ts = str(int(time.time()))
token = hmac.new(AD_SECRET.encode(), f"{user_id}|{ts}".encode(), hashlib.sha256).hexdigest()
# POST /api/ads/complete  {"ts": ts, "token": token}
```

Render Environment: `CLIPZY_ADS_ENABLED=1` aur `CLIPZY_AD_SECRET=<strong-random-secret>`.
Server-side limit: **4 claims / user / UTC day × 20 credits = 80 credits/day**.
Bina configured ad network ke ye endpoint `403` deta hai — fake "ad dekha" button nahi hai.

## 4) Credit usage

- Free renders: **0 credits** (unlimited, watermark-free).
- Logged-in user chaho to **"⚡ 1 credit use karo (priority render)"** checkbox ON kar sakta hai:
  1 credit charge hoti hai; render fail ho to auto-refund. Ledger me `Priority render` / `Priority render refund` entry.

## 5) API quick reference
- `GET /api/auth/me`, `GET /api/account`, `GET /api/billing/plans`
- `POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout`
- `POST /api/billing/order`, `POST /api/billing/verify`, `POST /api/billing/webhook`
- `POST /api/ads/complete`, `POST /api/credits/use`

Sessions: `clipzy_sid` HttpOnly + SameSite=Lax + Secure (HTTPS), 30 din; password `scrypt` (N=16384).
State-changing requests me `Origin` header host se match hona chahiye (basic CSRF protection).
