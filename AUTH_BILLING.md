# Clipzy Studio — Real Login / Credits / Cashfree + Razorpay / Rewarded Ads

Creator: **Hariom Shakhya**

Ye system **real** hai: password scrypt hashing, HttpOnly signed sessions, SQLite/Postgres ledger,
**Cashfree** ya **Razorpay** se real order creation + HMAC signature/webhook verification + payment
status verification, aur rate-limited rewarded-ad credit callback. Koi fake "pay button", fake ad
timer ya demo balance nahi hai.

> **Free studio** hamesha bina login aur bina watermark ke unlimited chalega.
> Account optional hai — isme credits, plan history aur activity ledger milta hai.
> **Credits expire nahi hote** aur **cancel anytime** (ek-time credit packs; auto-renew nahi).

## 1) Permanent accounts (IMPORTANT on Render free)

Render free tier par filesystem **ephemeral** hai: restart/redeploy par local SQLite file delete ho sakti hai.
Accounts permanent rakhne ke liye free **Neon PostgreSQL** use karo:

1. https://neon.tech par free account banao → ek project + database `clipzy` banao.
2. Connection string copy karo (`postgresql://user:pass@ep-....neon.tech/clipzy?sslmode=require`).
3. Render dashboard → Environment → `DATABASE_URL` add karo.
4. `requirements.txt` me `psycopg2-binary` pehle se hai; restart par tables auto-create/migrate ho jayengi.

Local testing ke liye kuch nahi karna: DB default `<DATA>/clipzy.sqlite3` hai.

## 2) Payment provider: Cashfree (Recommended) ya Razorpay

`CLIPZY_PAY_PROVIDER` se choose karo (`cashfree` / `razorpay`). Agar chhoda to jiske keys set hon woh
auto-active ho jata hai (**Cashfree priority**). Dono ke keys ho to ek hi time par ek provider active.

### Option A — Cashfree (UPI + Cards + Netbanking)

1. https://merchant.cashfree.com par account banao → KYC complete karo.
2. **Developers → API Keys** se `App ID` (Client ID) aur `Secret Key` copy karo.
3. **Developers → Webhooks** me webhook URL add karo:
   `https://clipzy-studio-bxp9.onrender.com/api/billing/webhook`
   Event: `PAYMENT_SUCCESS_WEBHOOK` (ya all payment events).
4. **Developers → Whitelisted Domains** me apna domain add karo
   (`clipzy-studio-bxp9.onrender.com` aur custom domain, agar hai).
5. Render Environment me set karo:

| Variable | Value |
|---|---|
| `CLIPZY_PAY_PROVIDER` | `cashfree` |
| `CLIPZY_CASHFREE_CLIENT_ID` | App ID / Client ID |
| `CLIPZY_CASHFREE_CLIENT_SECRET` | Secret Key |
| `CLIPZY_CASHFREE_SANDBOX` | `1` sirf sandbox testing ke liye; production ke liye chhodo ya `0` |

6. Manual Re-deploy karo. Account modal me **Mobile number** field aayegi (Cashfree order API ko
   10-digit Indian phone chahiye) aur **Buy credits** buttons active honge.

**Checkout flow (Cashfree):**
1. `POST /api/billing/order {"plan":"explorer","phone":"9876543210"}` →
   `POST https://api.cashfree.com/pg/orders` (`x-client-id`, `x-client-secret`, `x-api-version: 2025-01-01`)
   → `order_id` + `payment_session_id`.
2. Browser me official `https://sdk.cashfree.com/js/v3/cashfree.js` →
   `Cashfree({mode}).checkout({paymentSessionId, redirectTarget:'_modal'})`.
3. `POST /api/billing/verify {"order_id":"...","provider":"cashfree"}` →
   `GET /pg/orders/{order_id}` se `order_status == PAID` aur amount match verify.
4. `/api/billing/webhook` → `x-webhook-signature = Base64(HMAC_SHA256(x-webhook-timestamp + rawBody, clientSecret))`,
   timestamp freshness check, `PAYMENT_SUCCESS_WEBHOOK` + `payment_status == SUCCESS` + amount match.
5. `order_paid()` **idempotent** (double credit nahi) → ledger entry + plan update.

> Sandbox testing ke liye Cashfree Dev Studio se test order pay kar sakte ho; live keys ke bina real
> payment nahi hota. Webhook alag URL chahiye to `/api/billing/webhook/cashfree` bhi available hai.

### Option B — Razorpay (UPI + Cards)

1. https://dashboard.razorpay.com → Live/Test account → KYC → **API Keys** generate karo.
2. Settings → Webhooks → `https://clipzy-studio-bxp9.onrender.com/api/billing/webhook`,
   events `payment.captured`, `order.paid`, secret copy karo.
3. Render Environment me set karo:

| Variable | Value |
|---|---|
| `CLIPZY_PAY_PROVIDER` | `razorpay` |
| `CLIPZY_RAZORPAY_KEY_ID` | `rzp_live_...` ya `rzp_test_...` |
| `CLIPZY_RAZORPAY_SECRET` | API secret |
| `CLIPZY_RAZORPAY_WEBHOOK_SECRET` | Webhook secret |

Checkout: `POST /api/billing/order` → Razorpay `/v1/orders` → `checkout.js` →
`POST /api/billing/verify` me `HMAC_SHA256(order_id|payment_id, secret)` + `/v1/payments/<id>` se
`captured` + amount match → webhook `X-Razorpay-Signature` → idempotent credit grant.

### Exact plans (dono providers ke liye same; `accounts.py` → `PLANS`)
| Plan | Price | Credits |
|---|---:|---:|
| Explorer | ₹25 | 400 |
| Explorer 3× | ₹55 | 1,200 |
| Starter 10× | ₹250 | 4,000 |

## 2B) Google Sign-In (1-click Login / Sign up)

Login/Sign up modal me **🔵 Continue with Google** button hamesha dikhta hai. Real Google OAuth 2.0
Authorization Code flow (server-side client secret + single-use CSRF `state` + HttpOnly cookie +
Google `tokeninfo` audience/email_verified check), koi fake login nahi.

1. https://console.cloud.google.com → project banao (ya existing) → **APIs & Services → OAuth consent screen**:
   - User Type: **External**, app name `Clipzy Studio`, developer/support email apna,
     Authorized domain: `onrender.com` (aur custom domain agar hai), test users me apna Google ID add karo
     (jab tak app "Testing" me hai). Production ke liye **Publish App** karo.
2. **APIs & Services → Credentials → Create Credentials → OAuth client ID → Web application**:
   - **Authorized redirect URIs** me add karo:
     `https://clipzy-studio-bxp9.onrender.com/api/auth/google/callback`
     (custom domain ho to uska `/api/auth/google/callback` bhi add karo)
   - **Client ID** aur **Client secret** copy karo.
3. Render → Environment me set karo:

| Variable | Value |
|---|---|
| `CLIPZY_GOOGLE_CLIENT_ID` | `....apps.googleusercontent.com` |
| `CLIPZY_GOOGLE_CLIENT_SECRET` | Google Client secret |
| `CLIPZY_GOOGLE_REDIRECT_URI` | *(optional)* default: request host + `/api/auth/google/callback` |

4. Manual Re-deploy → **Continue with Google** active ho jayega. Pehli baar Google sign-in par
   same-email account automatically link ho jata hai; Google-only accounts par password login band hota hai.

> Bina keys ke button dikhta hai par click par clear message aata hai ("Google Sign-In abhi configure
> nahi hai") — email/password signup waise hi kaam karta hai.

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
- `GET /api/auth/google/start`, `GET /api/auth/google/callback` (OAuth 2.0 redirect flow)
- `POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout`
- `POST /api/billing/order`, `POST /api/billing/verify`, `POST /api/billing/webhook` (`/cashfree`)
- `POST /api/ads/complete`, `POST /api/credits/use`

Sessions: `clipzy_sid` HttpOnly + SameSite=Lax + Secure (HTTPS), 30 din; password `scrypt` (N=16384).
State-changing requests me `Origin` header host se match hona chahiye (basic CSRF protection).
