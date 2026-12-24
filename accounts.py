"""Real accounts, sessions, credit ledger, Cashfree/Razorpay orders and rewarded-ad claims.

Storage: SQLite by default; PostgreSQL when DATABASE_URL is set (e.g. free Neon).
No fake payments: order creation + HMAC webhook/signature verification go through
the real Cashfree or Razorpay REST API and are only enabled when merchant keys exist.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

LOCK = threading.RLock()
DB_PATH = Path(os.environ.get("CLIPZY_DB", "") or
               (Path(os.environ.get("CLIPZY_DATA", os.environ.get("TMPDIR", "/tmp"))) /
                "clipzy-studio-data" / "clipzy.sqlite3"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
RAZORPAY_KEY = os.environ.get("CLIPZY_RAZORPAY_KEY_ID", "").strip()
RAZORPAY_SECRET = os.environ.get("CLIPZY_RAZORPAY_SECRET", "").strip()
WEBHOOK_SECRET = os.environ.get("CLIPZY_RAZORPAY_WEBHOOK_SECRET", "").strip()
CASHFREE_ID = os.environ.get("CLIPZY_CASHFREE_CLIENT_ID", "").strip()
CASHFREE_SECRET = os.environ.get("CLIPZY_CASHFREE_CLIENT_SECRET", "").strip()
CASHFREE_SANDBOX = os.environ.get("CLIPZY_CASHFREE_SANDBOX", "") == "1"
PAY_PROVIDER = os.environ.get("CLIPZY_PAY_PROVIDER", "").strip().lower()
GOOGLE_CLIENT_ID = os.environ.get("CLIPZY_GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("CLIPZY_GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI = os.environ.get("CLIPZY_GOOGLE_REDIRECT_URI", "").strip()
ADS_ENABLED = os.environ.get("CLIPZY_ADS_ENABLED", "") == "1"
AD_SECRET = os.environ.get("CLIPZY_AD_SECRET", "").strip()
SESSION_DAYS = 30

# Exact plans from the product spec (INR paise -> credits, never expire)
PLANS = {
    "explorer":   {"name": "Explorer",     "amount": 2500,  "credits": 400,  "price": "₹25",  "tag": "1×"},
    "explorer3x": {"name": "Explorer 3×",  "amount": 5500,  "credits": 1200, "price": "₹55",  "tag": "3×"},
    "starter10x": {"name": "Starter 10×",  "amount": 25000, "credits": 4000, "price": "₹250", "tag": "10×"},
}
AD_CREDITS = 20
AD_DAILY_LIMIT = 4  # 4 ads -> 80 credits / day


class AccountError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def razorpay_configured() -> bool:
    return bool(RAZORPAY_KEY and RAZORPAY_SECRET)


def cashfree_configured() -> bool:
    return bool(CASHFREE_ID and CASHFREE_SECRET)


def active_provider() -> str:
    """Chosen payment provider: CLIPZY_PAY_PROVIDER, else auto-detect configured keys."""
    if PAY_PROVIDER in ("cashfree", "razorpay"):
        return PAY_PROVIDER if (cashfree_configured() if PAY_PROVIDER == "cashfree"
                                else razorpay_configured()) else ""
    if cashfree_configured():
        return "cashfree"
    if razorpay_configured():
        return "razorpay"
    return ""


def billing_configured() -> bool:
    return bool(active_provider())


def google_configured() -> bool:
    return bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)


def ads_configured() -> bool:
    return ADS_ENABLED and bool(AD_SECRET)


def _pg():
    import psycopg2  # optional; only needed when DATABASE_URL is set
    return psycopg2.connect(DATABASE_URL, sslmode="require" if "localhost" not in DATABASE_URL else "prefer")


def _conn():
    if DATABASE_URL:
        return _pg()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(DB_PATH), timeout=15)
    c.row_factory = sqlite3.Row
    return c


def _sql(sql: str) -> str:
    return sql.replace("%s", "?") if not DATABASE_URL else sql


def _exec(sql: str, args=(), *, fetch: str = ""):
    with LOCK:
        c = _conn()
        try:
            cur = c.cursor()
            cur.execute(_sql(sql), args)
            if fetch == "one":
                row = cur.fetchone()
                return dict(row) if row else None
            if fetch == "all":
                return [dict(r) for r in cur.fetchall()]
            c.commit()
            return None
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()


def _one(sql: str, args=()):
    return _exec(sql, args, fetch="one")


def _all(sql: str, args=()):
    return _exec(sql, args, fetch="all")


def init():
    serial = "SERIAL" if DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT"
    _exec("""CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
        pass_hash TEXT NOT NULL, credits INTEGER NOT NULL DEFAULT 0,
        total_credits INTEGER NOT NULL DEFAULT 0, plan TEXT NOT NULL DEFAULT 'free',
        phone TEXT NOT NULL DEFAULT '', google_sub TEXT NOT NULL DEFAULT '',
        created REAL NOT NULL)""")
    _exec("""CREATE TABLE IF NOT EXISTS oauth_states (
        state TEXT PRIMARY KEY, expires REAL NOT NULL)""")
    _exec("""CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires REAL NOT NULL)""")
    _exec(f"""CREATE TABLE IF NOT EXISTS ledger (
        id {serial}, user_id TEXT NOT NULL, delta INTEGER NOT NULL,
        reason TEXT NOT NULL, ref TEXT NOT NULL DEFAULT '', created REAL NOT NULL)""")
    _exec("""CREATE TABLE IF NOT EXISTS orders (
        razorpay_order_id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
        plan TEXT NOT NULL, amount INTEGER NOT NULL, credits INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'created', payment_id TEXT NOT NULL DEFAULT '',
        provider TEXT NOT NULL DEFAULT 'razorpay', created REAL NOT NULL)""")
    _exec(f"""CREATE TABLE IF NOT EXISTS ad_claims (
        id {serial}, user_id TEXT NOT NULL, day TEXT NOT NULL, created REAL NOT NULL)""")
    for table, col, typ in (("users", "phone", "TEXT NOT NULL DEFAULT ''"),
                            ("users", "google_sub", "TEXT NOT NULL DEFAULT ''"),
                            ("orders", "provider", "TEXT NOT NULL DEFAULT 'razorpay'")):
        try:
            _exec(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        except Exception:
            pass  # column already exists on older databases


def _hash_pw(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt$" + salt.hex() + "$" + dk.hex()


def _verify_pw(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, dk_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        dk = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex),
                            n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(dk, bytes.fromhex(dk_hex))
    except Exception:
        return False


def _public(u: dict) -> dict:
    return {"id": u["id"], "email": u["email"], "name": u["name"],
            "credits": u["credits"], "total_credits": u["total_credits"],
            "plan": u["plan"], "phone": u.get("phone", ""), "created": u["created"]}


def norm_phone(raw) -> str:
    s = re.sub(r"[\s\-()]", "", str(raw or ""))
    if s.startswith("+91"):
        s = s[3:]
    elif s.startswith("91") and len(s) == 12:
        s = s[2:]
    if not re.fullmatch(r"[6-9]\d{9}", s):
        raise AccountError("Cashfree checkout ke liye 10-digit Indian mobile number daalo", 400)
    return s


def set_phone(user_id: str, raw) -> str:
    phone = norm_phone(raw)
    _exec("UPDATE users SET phone=%s WHERE id=%s", (phone, user_id))
    return phone


def signup(name: str, email: str, password: str) -> dict:
    email = str(email or "").strip().lower()
    name = str(name or "").strip()[:60]
    password = str(password or "")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise AccountError("Valid email daalo")
    if len(name) < 2:
        raise AccountError("Naam kam se kam 2 characters ka ho")
    if len(password) < 8:
        raise AccountError("Password kam se kam 8 characters ka ho")
    uid = secrets.token_hex(8)
    try:
        _exec("INSERT INTO users (id,email,name,pass_hash,credits,total_credits,plan,created) "
              "VALUES (%s,%s,%s,%s,0,0,'free',%s)",
              (uid, email, name, _hash_pw(password), time.time()))
    except Exception as e:
        if "UNIQUE" in str(e).upper() or "duplicate" in str(e).lower():
            raise AccountError("Ye email pehle se registered hai — login karo", 409)
        raise
    return _public(_one("SELECT * FROM users WHERE id=%s", (uid,)))


def login(email: str, password: str) -> dict:
    u = _one("SELECT * FROM users WHERE email=%s", (str(email or "").strip().lower(),))
    if u and str(u["pass_hash"]).startswith("oauth:"):
        raise AccountError("Ye account Google se bana hai — 'Continue with Google' use karo", 400)
    if not u or not _verify_pw(str(password or ""), u["pass_hash"]):
        raise AccountError("Email ya password galat hai", 401)
    return _public(u)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def session_create(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    exp = time.time() + SESSION_DAYS * 86400
    _exec("INSERT INTO sessions (token_hash,user_id,expires) VALUES (%s,%s,%s)",
          (_token_hash(token), user_id, exp))
    return token


def session_user(token: str) -> dict | None:
    if not token:
        return None
    s = _one("SELECT * FROM sessions WHERE token_hash=%s", (_token_hash(token),))
    if not s or s["expires"] < time.time():
        return None
    u = _one("SELECT * FROM users WHERE id=%s", (s["user_id"],))
    return _public(u) if u else None


def session_delete(token: str):
    if token:
        _exec("DELETE FROM sessions WHERE token_hash=%s", (_token_hash(token),))


def user_by_id(user_id: str) -> dict | None:
    u = _one("SELECT * FROM users WHERE id=%s", (user_id,))
    return _public(u) if u else None


def credit(user_id: str, delta: int, reason: str, ref: str = "") -> int:
    """Apply a credit delta atomically; returns new balance."""
    with LOCK:
        u = _one("SELECT credits,total_credits FROM users WHERE id=%s", (user_id,))
        if not u:
            raise AccountError("User nahi mila", 404)
        new = u["credits"] + delta
        if new < 0:
            raise AccountError("Credits kam hain — plan ya rewarded ads se credits add karo", 402)
        tot = u["total_credits"] + max(0, delta)
        _exec("UPDATE users SET credits=%s,total_credits=%s WHERE id=%s", (new, tot, user_id))
        _exec("INSERT INTO ledger (user_id,delta,reason,ref,created) VALUES (%s,%s,%s,%s,%s)",
              (user_id, delta, reason, ref, time.time()))
        return new


def ledger(user_id: str, limit: int = 30) -> list[dict]:
    return _all("SELECT delta,reason,ref,created FROM ledger WHERE user_id=%s "
                "ORDER BY id DESC LIMIT %s", (user_id, int(limit)))


def order_create(user_id: str, order_id: str, plan: str, amount: int, credits: int,
                 provider: str = "razorpay"):
    _exec("INSERT INTO orders (razorpay_order_id,user_id,plan,amount,credits,status,provider,created) "
          "VALUES (%s,%s,%s,%s,%s,'created',%s,%s)",
          (order_id, user_id, plan, amount, credits, provider, time.time()))


def order_get(order_id: str) -> dict | None:
    return _one("SELECT * FROM orders WHERE razorpay_order_id=%s", (order_id,))


def order_paid(order_id: str, payment_id: str, provider: str = "") -> dict | None:
    """Mark an order paid + grant credits exactly once (idempotent)."""
    with LOCK:
        o = order_get(order_id)
        if not o or o["status"] == "paid":
            return None
        prov = provider or o.get("provider") or "razorpay"
        _exec("UPDATE orders SET status='paid',payment_id=%s,provider=%s WHERE razorpay_order_id=%s",
              (payment_id, prov, order_id))
        _exec("UPDATE users SET plan=%s WHERE id=%s", (o["plan"], o["user_id"]))
        label = prov.capitalize()
        credit(o["user_id"], o["credits"], f"{label} payment · " + PLANS.get(o["plan"], {}).get("name", o["plan"]),
               order_id)
        return o


def ad_claim(user_id: str) -> tuple[int, int]:
    """Real rewarded-ad credit claim, rate-limited to 4/day = 80 credits.

    Callable only from a configured ad-network reward callback signed with AD_SECRET.
    Returns (credits_added, remaining_today).
    """
    with LOCK:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        used = _one("SELECT COUNT(*) AS n FROM ad_claims WHERE user_id=%s AND day=%s", (user_id, day))["n"]
        if used >= AD_DAILY_LIMIT:
            raise AccountError("Aaj ke 4 rewarded ads already claim ho gaye (80 credits). Kal phir try karo.", 429)
        _exec("INSERT INTO ad_claims (user_id,day,created) VALUES (%s,%s,%s)", (user_id, day, time.time()))
        credit(user_id, AD_CREDITS, "Rewarded ad #" + str(used + 1), day)
        return AD_CREDITS, AD_DAILY_LIMIT - used - 1


def ad_status(user_id: str) -> dict:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    used = _one("SELECT COUNT(*) AS n FROM ad_claims WHERE user_id=%s AND day=%s", (user_id, day))["n"]
    return {"used": used, "limit": AD_DAILY_LIMIT, "per_ad": AD_CREDITS,
            "remaining": max(0, AD_DAILY_LIMIT - used)}


# ---------------------------- Real Razorpay REST ----------------------------
def razorpay_order(user_id: str, plan: str) -> dict:
    if not razorpay_configured():
        raise AccountError("Razorpay abhi configure nahi hai (merchant keys nahi hain). Free studio unlimited chal raha hai.", 503)
    cfg = PLANS.get(plan)
    if not cfg:
        raise AccountError("Unknown plan", 400)
    auth = base64.b64encode(f"{RAZORPAY_KEY}:{RAZORPAY_SECRET}".encode()).decode()
    body = json.dumps({"amount": cfg["amount"], "currency": "INR",
                       "receipt": f"clipzy-{user_id}-{int(time.time())}",
                       "notes": {"user_id": user_id, "plan": plan}}).encode()
    req = urllib.request.Request(
        "https://api.razorpay.com/v1/orders", data=body, method="POST",
        headers={"Authorization": "Basic " + auth, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            r = json.load(resp)
    except Exception as e:
        detail = ""
        if hasattr(e, "read"):
            detail = e.read().decode("utf-8", "replace")[:200]
        raise AccountError("Razorpay order create failed: " + (detail or str(e)), 502)
    order_create(user_id, r["id"], plan, cfg["amount"], cfg["credits"], "razorpay")
    return {"provider": "razorpay", "order_id": r["id"], "amount": cfg["amount"],
            "currency": "INR", "key_id": RAZORPAY_KEY, "credits": cfg["credits"],
            "plan": plan, "name": cfg["name"],
            "description": "Clipzy Studio credits (never expire)"}


def razorpay_payment(payment_id: str) -> dict:
    """Fetch authoritative payment status/amount from Razorpay."""
    if not razorpay_configured():
        raise AccountError("Razorpay configured nahi hai", 503)
    if not re.fullmatch(r"pay_[A-Za-z0-9_]+", str(payment_id or "")):
        raise AccountError("Invalid payment id", 400)
    auth = base64.b64encode(f"{RAZORPAY_KEY}:{RAZORPAY_SECRET}".encode()).decode()
    req = urllib.request.Request(f"https://api.razorpay.com/v1/payments/{payment_id}",
                                 headers={"Authorization": "Basic " + auth})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def verify_payment_signature(order_id: str, payment_id: str, signature: str) -> bool:
    if not RAZORPAY_SECRET:
        return False
    expected = hmac.new(RAZORPAY_SECRET.encode(),
                        f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature or "").strip())


def verify_webhook(raw: bytes, signature: str) -> bool:
    if not WEBHOOK_SECRET:
        return False
    expected = hmac.new(WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature or "").strip())


# ---------------------------- Real Cashfree REST ----------------------------
CF_BASE = "https://sandbox.cashfree.com/pg" if CASHFREE_SANDBOX else "https://api.cashfree.com/pg"
CF_VERSION = "2025-01-01"


def _cf_headers() -> dict:
    return {"x-client-id": CASHFREE_ID, "x-client-secret": CASHFREE_SECRET,
            "x-api-version": CF_VERSION, "Content-Type": "application/json",
            "Accept": "application/json"}


def _cf_get(path: str) -> dict:
    req = urllib.request.Request(CF_BASE + path, headers=_cf_headers())
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def cashfree_order(user_id: str, plan: str, phone: str, return_url: str = "") -> dict:
    if not cashfree_configured():
        raise AccountError("Cashfree abhi configure nahi hai (merchant keys nahi hain).", 503)
    cfg = PLANS.get(plan)
    if not cfg:
        raise AccountError("Unknown plan", 400)
    u = _one("SELECT * FROM users WHERE id=%s", (user_id,))
    if not u:
        raise AccountError("User nahi mila", 404)
    phone = set_phone(user_id, phone) if phone else u.get("phone", "")
    phone = norm_phone(phone)
    oid = f"clipzy_{user_id}_{secrets.token_hex(5)}"
    body = {
        "order_id": oid,
        "order_amount": round(cfg["amount"] / 100, 2),
        "order_currency": "INR",
        "customer_details": {"customer_id": user_id, "customer_name": u["name"],
                             "customer_email": u["email"], "customer_phone": phone},
    }
    if return_url:
        body["order_meta"] = {"return_url": return_url}
    req = urllib.request.Request(CF_BASE + "/orders", data=json.dumps(body).encode(),
                                 method="POST", headers=_cf_headers())
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            r = json.load(resp)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:240]
        raise AccountError("Cashfree order create failed: " + detail, 502)
    except Exception as e:
        raise AccountError("Cashfree order create failed: " + str(e)[:200], 502)
    session_id = r.get("payment_session_id", "")
    if not session_id:
        raise AccountError("Cashfree ne payment_session_id nahi diya", 502)
    order_create(user_id, oid, plan, cfg["amount"], cfg["credits"], "cashfree")
    return {"provider": "cashfree", "mode": "sandbox" if CASHFREE_SANDBOX else "production",
            "order_id": oid, "payment_session_id": session_id, "amount": cfg["amount"],
            "currency": "INR", "credits": cfg["credits"], "plan": plan, "name": cfg["name"],
            "description": "Clipzy Studio credits (never expire)"}


def cashfree_order_status(order_id: str) -> dict:
    """Authoritative server-side order status from Cashfree."""
    if not cashfree_configured():
        raise AccountError("Cashfree configured nahi hai", 503)
    if not re.fullmatch(r"clipzy_[a-f0-9]{16}_[a-f0-9]{10}", str(order_id or "")):
        raise AccountError("Invalid Cashfree order id", 400)
    return _cf_get("/orders/" + order_id)


def verify_cashfree_webhook(raw: bytes, ts: str, signature: str) -> bool:
    """HMAC-SHA256(x-webhook-timestamp + rawBody, clientSecret) -> base64."""
    if not CASHFREE_SECRET or not ts:
        return False
    try:
        t = float(ts)
        if t > 1e12:
            t /= 1000.0
        if abs(time.time() - t) > 600:
            return False
    except Exception:
        return False
    expected = base64.b64encode(hmac.new(CASHFREE_SECRET.encode(),
                                         ts.encode() + raw, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(expected, str(signature or "").strip())


def verify_ad_token(user_id: str, token: str, ts: str) -> bool:
    """HMAC token issued by your real ad-network reward callback."""
    if not AD_SECRET:
        return False
    try:
        if abs(time.time() - float(ts)) > 300:
            return False
    except Exception:
        return False
    expected = hmac.new(AD_SECRET.encode(), f"{user_id}|{ts}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(token or "").strip())


# ---------------------------- Real Google OAuth 2.0 ----------------------------
def oauth_state_new() -> str:
    state = secrets.token_urlsafe(24)
    _exec("INSERT INTO oauth_states (state,expires) VALUES (%s,%s)", (state, time.time() + 600))
    _exec("DELETE FROM oauth_states WHERE expires < %s", (time.time(),))
    return state


def oauth_state_consume(state: str) -> bool:
    state = str(state or "")
    if not state:
        return False
    with LOCK:
        s = _one("SELECT * FROM oauth_states WHERE state=%s", (state,))
        if not s or s["expires"] < time.time():
            return False
        _exec("DELETE FROM oauth_states WHERE state=%s", (state,))
        return True


def google_auth_url(redirect_uri: str, state: str) -> str:
    q = urlencode({"client_id": GOOGLE_CLIENT_ID, "redirect_uri": redirect_uri,
                   "response_type": "code", "scope": "openid email profile",
                   "state": state, "prompt": "select_account", "access_type": "online"})
    return "https://accounts.google.com/o/oauth2/v2/auth?" + q


def _json_url(url: str, data: bytes | None = None, headers: dict | None = None, method: str = "GET") -> dict:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def google_exchange(code: str, redirect_uri: str) -> dict:
    """Exchange authorization code for tokens using server-side client secret."""
    if not google_configured():
        raise AccountError("Google Sign-In configure nahi hai", 503)
    body = urlencode({"code": str(code or ""), "client_id": GOOGLE_CLIENT_ID,
                      "client_secret": GOOGLE_CLIENT_SECRET, "redirect_uri": redirect_uri,
                      "grant_type": "authorization_code"}).encode()
    return _json_url("https://oauth2.googleapis.com/token", data=body, method="POST",
                     headers={"Content-Type": "application/x-www-form-urlencoded"})


def google_identity(tokens: dict) -> dict:
    """Validate Google id_token via Google's tokeninfo endpoint, else userinfo."""
    id_token = tokens.get("id_token", "")
    if id_token:
        info = _json_url("https://oauth2.googleapis.com/tokeninfo?" +
                         urlencode({"id_token": id_token}))
        if info.get("aud") != GOOGLE_CLIENT_ID:
            raise AccountError("Google token audience mismatch", 401)
        if info.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
            raise AccountError("Google issuer invalid", 401)
        if str(info.get("email_verified", "")).lower() != "true":
            raise AccountError("Google email verified nahi hai", 401)
        return info
    access = tokens.get("access_token", "")
    if not access:
        raise AccountError("Google se token nahi mila", 401)
    info = _json_url("https://www.googleapis.com/oauth2/v3/userinfo",
                     headers={"Authorization": "Bearer " + access})
    if not info.get("sub") or not info.get("email") or not info.get("email_verified"):
        raise AccountError("Google profile verify nahi hua", 401)
    return info


def oauth_upsert(sub: str, email: str, name: str) -> dict:
    """Find or create a real account from a verified Google identity."""
    sub = str(sub or "").strip()
    email = str(email or "").strip().lower()
    name = str(name or "").strip()[:60] or email.split("@")[0]
    if not sub or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise AccountError("Google identity incomplete hai", 400)
    with LOCK:
        u = _one("SELECT * FROM users WHERE google_sub=%s", (sub,))
        if u:
            return _public(u)
        u = _one("SELECT * FROM users WHERE email=%s", (email,))
        if u:
            _exec("UPDATE users SET google_sub=%s WHERE id=%s", (sub, u["id"]))
            return _public(_one("SELECT * FROM users WHERE id=%s", (u["id"],)))
        uid = secrets.token_hex(8)
        _exec("INSERT INTO users (id,email,name,pass_hash,credits,total_credits,plan,google_sub,created) "
              "VALUES (%s,%s,%s,%s,0,0,'free',%s,%s)",
              (uid, email, name, "oauth:google", sub, time.time()))
        return _public(_one("SELECT * FROM users WHERE id=%s", (uid,)))
