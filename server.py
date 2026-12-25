#!/usr/bin/env python3
"""Clipzy Studio — real Chrome-runnable AI-style clipping workspace.
Uses yt-dlp + ffmpeg + libass. No third-party Python packages.
"""
from __future__ import annotations

import hmac
import json
import mimetypes
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import urllib.error
from urllib.parse import parse_qs, unquote, urlparse

import accounts
import competitors
import music
import pipeline
import publish
import transcribe
import viral

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DATA = Path(os.environ.get("CLIPZY_DATA", str(Path(os.environ.get("TMPDIR", "/tmp")) / "clipzy-studio-data")))
DATA.mkdir(parents=True, exist_ok=True)
MUSIC_DIR = ROOT / "music_assets" if (ROOT / "music_assets").is_dir() else DATA / "music"
COOKIES_FILE = DATA / "youtube_cookies.txt"
OWNER_KEY = os.environ.get("CLIPZY_OWNER_KEY", "")
if not os.environ.get("CLIPZY_DB"):
    accounts.DB_PATH = DATA / "clipzy.sqlite3"
GSC_FILE = re.fullmatch(r"google[A-Za-z0-9_-]{10,80}\.html",
                        os.environ.get("CLIPZY_GSC_VERIFY", "").strip()) and os.environ["CLIPZY_GSC_VERIFY"].strip()
GSC_META = re.sub(r"[^A-Za-z0-9_-]", "", os.environ.get("CLIPZY_GSC_META", "").strip())
accounts.init()

LOCK = threading.Lock()
ASR_LOCK = threading.Lock()
PROJECTS: dict[str, dict] = {}
JOBS: dict[str, dict] = {}


def new_project() -> tuple[str, Path]:
    pid = uuid.uuid4().hex[:10]
    pdir = DATA / pid
    pdir.mkdir(parents=True, exist_ok=True)
    with LOCK:
        PROJECTS[pid] = {
            "id": pid, "status": "queued", "stage": "Starting...", "progress": 0,
            "error": "", "title": "", "source": "", "meta": {}, "moments": [],
            "words": [], "created": time.time(),
        }
    return pid, pdir


def find_source(pdir: Path) -> Path | None:
    for f in sorted(pdir.iterdir()):
        if f.name.startswith("source.") and not f.name.endswith(".info.json") and f.is_file():
            return f
    return None


def save_json(pdir: Path, name: str, obj):
    (pdir / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def load_json(pdir: Path, name: str, default):
    p = pdir / name
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def update(pid: str, **kwargs):
    with LOCK:
        if pid in PROJECTS:
            PROJECTS[pid].update(kwargs)


def download_job(pid: str, pdir: Path, url: str):
    update(pid, status="downloading", stage="Connecting to source...", progress=2, title=url[:100])
    # Cloud/datacenter IPs often hit YouTube's bot check with the default web client.
    # Try alternative player clients first, then the default node challenge solver.
    attempts = [
        ["--extractor-args", "youtube:player_client=tv_embedded,android_vr,mweb"],
        ["--extractor-args", "youtube:player_client=tv_embedded"],
        [],
    ]
    last_err = ""
    for extra in attempts:
        for f in pdir.glob("source.*"):
            if f.name != "source.info.json" and f.is_file():
                f.unlink()
        cmd = [
            "yt-dlp", "--js-runtimes", "node", "--no-playlist", "--newline", "--write-info-json",
            "-f", "best[height<=720][ext=mp4][acodec!=none]/best[height<=720][acodec!=none]/best[ext=mp4]/best",
        ]
        if COOKIES_FILE.is_file() and COOKIES_FILE.stat().st_size > 20:
            cmd += ["--cookies", str(COOKIES_FILE)]
        cmd += ["-o", str(pdir / "source.%(ext)s"), *extra, url]
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in proc.stdout:
                line = line.rstrip()
                m = re.search(r"\[download\]\s+(\d+(?:\.\d+)?)%", line)
                if m:
                    update(pid, progress=min(75, 4 + float(m.group(1)) * 0.71), stage="Downloading video... " + m.group(1) + "%")
                elif "[Extracting URL]" in line:
                    update(pid, stage="Extracting video info...")
                elif "ERROR:" in line:
                    last_err = line[:400]
                    update(pid, error=last_err)
            rc = proc.wait()
            src = find_source(pdir)
            if rc == 0 and src:
                analyze_job(pid, pdir, src)
                return
        except Exception as e:
            last_err = str(e)[:400]
    if "not a bot" in last_err.lower():
        last_err = "YouTube ne is cloud IP ko block kiya hai → 'YouTube cookies' (optional) daalo ya video upload karo / doosra link try karo. " + last_err[:150]
    update(pid, status="error", error=last_err or "Video download failed (link may be private or blocked)")


def analyze_job(pid: str, pdir: Path, src: Path, clip_len: float = 25.0, max_clips: int = 6,
                section_from: float = 0.0, section_to: float | None = None):
    update(pid, status="analyzing", stage="Reading audio energy & visual motion...", progress=78, source=src.name)
    try:
        result = pipeline.analyze(src, clip_len=clip_len, max_clips=max_clips,
                                  section_from=section_from, section_to=section_to)
        title = PROJECTS[pid].get("title") or src.stem
        # Try reading yt-dlp title from info json if present
        info = pdir / "source.info.json"
        if info.exists():
            try:
                title = json.loads(info.read_text(encoding="utf-8")).get("title") or title
            except Exception:
                pass
        save_json(pdir, "analysis.json", result)
        words = load_json(pdir, "words.json", [])
        if not words and result["meta"].get("has_audio") and transcribe.available():
            update(pid, stage="Whisper: auto-transcribing speech...", progress=90)
            try:
                with ASR_LOCK:
                    words = transcribe.transcribe(src, max_seconds=600.0)
                if words:
                    save_json(pdir, "words.json", words)
            except Exception as e:
                print("[transcribe] failed:", e, flush=True)
        update(pid, status="ready", stage="Ready", progress=100, error="",
               title=title, meta=result["meta"], moments=result["moments"], words=words)
    except Exception as e:
        update(pid, status="error", error="Analysis failed: " + str(e)[:400])


def render_job(job_id: str, pid: str, pdir: Path, src: Path, settings: dict):
    def prog(p):
        with LOCK:
            JOBS[job_id]["progress"] = int(5 + p * 92)
    charged = False
    try:
        with LOCK:
            JOBS[job_id]["status"] = "rendering"
            JOBS[job_id]["stage"] = "Rendering MP4 with ffmpeg..."
        if JOBS[job_id].get("use_credits") and JOBS[job_id].get("user"):
            accounts.credit(JOBS[job_id]["user"], -1, "Priority render", job_id)
            charged = True
        out = pdir / f"clip_{job_id}.mp4"
        music_id = settings.get("music_id") or ""
        music_path = MUSIC_DIR / f"{music_id}.wav" if music_id and re.fullmatch(r"[a-z0-9_]+", music_id) else None
        logo_path = pdir / "logo.png" if (pdir / "logo.png").exists() else None
        def extra(name):
            f = pdir / name
            return f if f.is_file() else None
        pipeline.render_clip(
            src, out,
            start=float(settings.get("start", 0)), end=float(settings.get("end", 20)),
            ratio=str(settings.get("ratio", "9-16")),
            style=str(settings.get("style", "karaoke")),
            words=PROJECTS[pid].get("words") or [],
            focus=float(settings.get("focus", 0.5)),
            hl_color=str(settings.get("hl_color", "")),
            position=float(settings.get("position", 0.78)),
            speed=float(settings.get("speed", 1.0)),
            bg=str(settings.get("bg", "blur")),
            bg_color=str(settings.get("bg_color", ""))[:20],
            bg_image=extra("bg_image.png") or extra("bg_image.jpg"),
            reaction=extra("reaction.mp4") or extra("reaction.webm"),
            voiceover=extra("voiceover.wav") or extra("voiceover.webm") or extra("voiceover.mp3"),
            music=music_path if music_path and music_path.exists() else None,
            music_volume=float(settings.get("music_volume", 0.22)),
            hook=str(settings.get("hook", ""))[:100],
            logo=logo_path,
            progress_cb=prog,
        )
        thumb = pdir / f"thumb_{job_id}.jpg"
        pipeline.thumbnail(src, float(settings.get("start", 0)) + 1.0, thumb)
        pack = viral.generate(
            PROJECTS[pid].get("words") or [],
            moment=next((m for m in PROJECTS[pid].get("moments", [])
                         if abs(float(m.get("start", 0)) - float(settings.get("start", 0))) < 1.5), None),
            title=PROJECTS[pid].get("title", ""),
            start=float(settings.get("start", 0)), end=float(settings.get("end", 20)),
            extra_hashtags=settings.get("hashtags") or [],
        )
        with LOCK:
            JOBS[job_id].update(status="done", progress=100, stage="Ready",
                                url=f"/api/output/{pid}/{out.name}", filename=out.name,
                                thumbnail=f"/api/output/{pid}/{thumb.name}" if thumb.is_file() else "",
                                viral=pack)
    except Exception as e:
        if charged:
            try:
                accounts.credit(JOBS[job_id]["user"], 1, "Priority render refund", job_id)
            except Exception:
                pass
        with LOCK:
            JOBS[job_id].update(status="error", error=str(e)[:600])


def compile_job(job_id: str, files: list[Path], transition: str, out: Path, pid: str):
    try:
        with LOCK:
            JOBS[job_id]["status"] = "rendering"
            JOBS[job_id]["stage"] = "Stitching clips with transitions..."
        pipeline.compile_clips(files, out, transition=transition)
        with LOCK:
            JOBS[job_id].update(status="done", progress=100, stage="Ready",
                                url=f"/api/output/{pid}/{out.name}", filename=out.name)
    except Exception as e:
        with LOCK:
            JOBS[job_id].update(status="error", error=str(e)[:600])


class Handler(BaseHTTPRequestHandler):
    server_version = "ClipzyStudio/1.0"

    def log_message(self, fmt, *args):
        print(f"[{self.address_string()}] " + fmt % args, flush=True)

    def _send(self, code=200, data=b"", ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        has_cache = False
        if extra:
            items = list(extra.items()) if isinstance(extra, dict) else list(extra)
            has_cache = any(k.lower() == "cache-control" for k, _ in items)
            for k, v in items:
                self.send_header(k, v)
        if not has_cache:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, obj, code=200, extra=None):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8", extra)

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n > 0 else b""

    def _json_body(self) -> dict:
        try:
            return json.loads(self._body().decode("utf-8") or "{}")
        except Exception:
            return {}

    # ---------- real session auth ----------
    def _session_token(self) -> str:
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "clipzy_sid":
                return v.strip()
        return ""

    def _auth_user(self):
        return accounts.session_user(self._session_token())

    def _cookie(self, token: str = "", max_age: int = 0) -> str:
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto", "http").split(",")[0].strip() == "https" else ""
        return (f"clipzy_sid={token}; HttpOnly; SameSite=Lax; Path=/; "
                f"Max-Age={max_age}{secure}")

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host", "")
        return urlparse(origin).netloc == host

    def _oauth_cookie(self, state: str = "", max_age: int = 0) -> str:
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto", "http").split(",")[0].strip() == "https" else ""
        return f"clipzy_oauth={state}; HttpOnly; SameSite=Lax; Path=/; Max-Age={max_age}{secure}"

    def _redirect(self, location: str, extra=None):
        h = [("Location", location)] + (list(extra.items()) if isinstance(extra, dict) else list(extra or []))
        return self._send(302, b"", "text/plain; charset=utf-8", h)

    def _google_callback(self, qs):
        def fail(msg):
            from urllib.parse import quote
            return self._redirect("/?google_error=" + quote(msg[:80]),
                                  extra={"Set-Cookie": self._oauth_cookie("", 0)})
        if not accounts.google_configured():
            return fail("google_not_configured")
        code = (qs.get("code") or [""])[0]
        state = (qs.get("state") or [""])[0]
        raw = self.headers.get("Cookie", "")
        cookie_state = ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "clipzy_oauth":
                cookie_state = v.strip()
        if not state or not cookie_state or not hmac.compare_digest(state, cookie_state):
            return fail("invalid_state")
        if not accounts.oauth_state_consume(state):
            return fail("expired_state")
        try:
            redirect_uri = accounts.GOOGLE_REDIRECT_URI or self._public_url() + "/api/auth/google/callback"
            tokens = accounts.google_exchange(code, redirect_uri)
            ident = accounts.google_identity(tokens)
            u = accounts.oauth_upsert(ident.get("sub", ""), ident.get("email", ""), ident.get("name", ""))
            tok = accounts.session_create(u["id"])
            return self._redirect("/?google=ok", extra=[
                ("Set-Cookie", self._cookie(tok, accounts.SESSION_DAYS * 86400)),
                ("Set-Cookie", self._oauth_cookie("", 0)),
            ])
        except Exception as e:
            import sys
            print("[google oauth] " + type(e).__name__ + ": " + str(e)[:200], file=sys.stderr)
            return fail("google_failed")

    def _require_user(self) -> dict:
        if not self._origin_ok():
            raise accounts.AccountError("Origin verify nahi hua", 403)
        u = self._auth_user()
        if not u:
            raise accounts.AccountError("Pehle login karo", 401)
        return u

    def _billing_webhook(self, raw: bytes):
        """Verify real Cashfree or Razorpay webhook signature, then grant credits once."""
        ts = self.headers.get("X-Webhook-Timestamp", "")
        sig = self.headers.get("X-Webhook-Signature", "")
        if sig or ts:
            if not accounts.verify_cashfree_webhook(raw, ts, sig):
                raise accounts.AccountError("Cashfree webhook signature invalid", 401)
            ev = json.loads(raw.decode("utf-8") or "{}")
            data = ev.get("data", {})
            ord_ = data.get("order", {})
            pay = data.get("payment", {})
            oid = str(ord_.get("order_id") or "")
            o = accounts.order_get(oid)
            if o and ev.get("type") == "PAYMENT_SUCCESS_WEBHOOK" and pay.get("payment_status") == "SUCCESS":
                try:
                    amt_ok = abs(float(ord_.get("order_amount", 0)) - o["amount"] / 100) <= 0.01
                except Exception:
                    amt_ok = False
                if amt_ok:
                    accounts.order_paid(oid, str(pay.get("cf_payment_id") or oid), "cashfree")
            return self._json({"ok": True})

        rzp_sig = self.headers.get("X-Razorpay-Signature", "")
        if not accounts.verify_webhook(raw, rzp_sig):
            raise accounts.AccountError("Webhook signature invalid", 401)
        ev = json.loads(raw.decode("utf-8") or "{}")
        payload = ev.get("payload", {})
        order_id = ""
        payment_id = ""
        if "payment" in payload:
            payment_id = payload["payment"]["entity"].get("id", "")
            order_id = payload["payment"]["entity"].get("order_id", "")
        elif "order" in payload:
            order_id = payload["order"]["entity"].get("id", "")
        if order_id and ev.get("event") in ("payment.captured", "order.paid", "payment.authorized"):
            accounts.order_paid(order_id, payment_id, "razorpay")
        return self._json({"ok": True})

    def _stream(self, path: Path, download_name: str = "", extra_headers: dict | None = None):
        if not path.exists() or not path.is_file():
            return self._json({"error": "Not found"}, 404)
        ctype = (extra_headers or {}).get("Content-Type") or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        st = path.stat()
        size = st.st_size
        etag = f'"{int(st.st_mtime)}-{size}"'
        rng = self.headers.get("Range")
        cc = (extra_headers or {}).get("Cache-Control")
        if not cc:
            if download_name or "/api/" in self.path:
                cc = "no-store"
            elif path.suffix in {".html", ".css", ".js", ".webmanifest"} or ctype in {"text/html; charset=utf-8", "application/javascript", "text/css"}:
                # Revalidate on every load so deploys update instantly, but 304/ETag keeps it fast.
                cc = "no-cache, max-age=0, must-revalidate"
            elif ctype.startswith(("image/", "font/", "audio/", "video/")) or path.suffix in {".png", ".jpg", ".jpeg", ".webp", ".svg", ".woff2", ".woff"}:
                cc = "public, max-age=86400, stale-while-revalidate=604800"
            else:
                cc = "public, max-age=300"
        if self.headers.get("If-None-Match") == etag and not rng and not download_name:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cc)
            self.end_headers()
            return
        extra = {"Accept-Ranges": "bytes", "ETag": etag, "Cache-Control": cc, **(extra_headers or {})}
        if download_name:
            extra["Content-Disposition"] = f'attachment; filename="{download_name}"'
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            start = int(m.group(1)) if m and m.group(1) else 0
            end = int(m.group(2)) if m and m.group(2) else size - 1
            end = min(end, size - 1)
            length = max(0, end - start + 1)
            self.send_response(206)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(length))
            for k, v in extra.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                with path.open("rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(256 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            with path.open("rb") as f:
                shutil.copyfileobj(f, self.wfile)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        u = urlparse(self.path)
        path = unquote(u.path)
        parts = [p for p in path.split("/") if p]
        qs = parse_qs(u.query)

        if GSC_FILE and len(parts) == 1 and parts[0] == GSC_FILE:
            return self._send(200, f"google-site-verification: {GSC_FILE}".encode("utf-8"),
                              "text/plain; charset=utf-8")
        if not parts or path == "/":
            if GSC_META:
                html = (WEB / "index.html").read_text(encoding="utf-8")
                tag = f'<meta name="google-site-verification" content="{GSC_META}" />'
                return self._send(200, html.replace("</head>", tag + "\n</head>").encode("utf-8"),
                                  "text/html; charset=utf-8")
            return self._stream(WEB / "index.html")
        if parts[0] == "api":
            return self.api_get(parts[1:], qs)
        # Static files from web/
        safe = (WEB / path.lstrip("/")).resolve()
        if not safe.suffix:
            safe = safe.with_suffix(".html")
        if str(safe).startswith(str(WEB.resolve())) and safe.is_file():
            return self._stream(safe)
        self._json({"error": "Not found"}, 404)

    def _public_url(self) -> str:
        proto = self.headers.get("X-Forwarded-Proto", "https").split(",")[0].strip()
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host", "")
        return f"{proto}://{host}" if host else ""

    def api_get(self, parts, qs):
        if parts == ["auth", "google", "start"]:
            if not accounts.google_configured():
                return self._json({"error": "Google Sign-In abhi configure nahi hai (CLIPZY_GOOGLE_CLIENT_ID / SECRET set karo)."}, 503)
            state = accounts.oauth_state_new()
            redirect_uri = accounts.GOOGLE_REDIRECT_URI or self._public_url() + "/api/auth/google/callback"
            return self._redirect(accounts.google_auth_url(redirect_uri, state),
                                  extra={"Set-Cookie": self._oauth_cookie(state, 600)})
        if parts == ["auth", "google", "callback"]:
            return self._google_callback(qs)
        if parts == ["auth", "me"]:
            u = self._auth_user()
            return self._json({"user": u, "provider": accounts.active_provider(),
                               "razorpay": accounts.razorpay_configured(),
                               "cashfree": accounts.cashfree_configured(),
                               "google": accounts.google_configured(),
                               "ads": accounts.ads_configured(), "plans": accounts.PLANS,
                               "ad_info": accounts.ad_status(u["id"]) if u else None})
        if parts == ["billing", "plans"]:
            return self._json({"plans": accounts.PLANS, "provider": accounts.active_provider(),
                               "configured": accounts.billing_configured(),
                               "cashfree": accounts.cashfree_configured(),
                               "razorpay": accounts.razorpay_configured(),
                               "ad_credits": accounts.AD_CREDITS, "ad_daily_limit": accounts.AD_DAILY_LIMIT})
        if parts == ["account"]:
            u = self._auth_user()
            if not u:
                return self._json({"error": "Login karo"}, 401)
            orders = accounts._all("SELECT plan,amount,credits,status,payment_id,provider,created "
                                   "FROM orders WHERE user_id=%s ORDER BY created DESC LIMIT 15", (u["id"],))
            return self._json({"user": u, "ledger": accounts.ledger(u["id"]),
                               "orders": orders, "ad": accounts.ad_status(u["id"]),
                               "plans": accounts.PLANS, "provider": accounts.active_provider(),
                               "razorpay": accounts.razorpay_configured(),
                               "cashfree": accounts.cashfree_configured(),
                               "ads": accounts.ads_configured()})
        if parts == ["publish", "status"]:
            return self._json({**publish.status(), "enabled": bool(OWNER_KEY)})
        if parts == ["cookies"]:
            return self._json({"loaded": COOKIES_FILE.is_file() and COOKIES_FILE.stat().st_size > 20})
        if parts == ["health"]:
            return self._json({"ok": True, "service": "clipzy-studio", "whisper": transcribe.available()})
        if parts == ["music"]:
            return self._json({"tracks": music.ensure_tracks(MUSIC_DIR)})
        if len(parts) == 2 and parts[0] == "music" and re.fullmatch(r"[a-z0-9_]+\.wav", parts[1]):
            music.ensure_tracks(MUSIC_DIR)
            return self._stream(MUSIC_DIR / parts[1])
        if len(parts) == 2 and parts[0] == "projects":
            with LOCK:
                p = dict(PROJECTS.get(parts[1], {}))
            if not p:
                return self._json({"error": "Project not found"}, 404)
            return self._json(p)
        if len(parts) == 2 and parts[0] == "media":
            pdir = DATA / parts[1]
            src = find_source(pdir)
            if not src:
                return self._json({"error": "No source"}, 404)
            dl = qs.get("download", ["0"])[0] == "1"
            mime = mimetypes.guess_type(src.name)[0] or "video/mp4"
            return self._stream(src, f"clipzy-source-{parts[1]}{src.suffix}" if dl else "",
                                {"Content-Type": mime} if dl else None)
        if len(parts) == 2 and parts[0] == "export":
            pdir = DATA / parts[1]
            if not pdir.exists():
                return self._json({"error": "Not found"}, 404)
            words = load_json(pdir, "words.json", [])
            fmt = qs.get("format", ["srt"])[0].lower()
            if fmt not in ("srt", "vtt", "txt"):
                fmt = "srt"
            start = float(qs.get("start", ["0"])[0] or 0)
            end_q = qs.get("end", [""])[0]
            end = float(end_q) if end_q else None
            text = pipeline.export_subtitles(words, fmt, start, end)
            data = text.encode("utf-8")
            return self._send(200, data, "text/plain; charset=utf-8",
                              {"Content-Disposition": f'attachment; filename="clipzy-transcript-{parts[1]}.{fmt}"'})
        if len(parts) == 2 and parts[0] == "bookmarks":
            return self._json({"ids": load_json(DATA / parts[1], "bookmarks.json", [])})
        if len(parts) == 3 and parts[0] == "thumb":
            f = DATA / parts[1] / parts[2]
            if f.parent.parent == DATA and f.is_file():
                return self._stream(f)
            return self._json({"error": "Not found"}, 404)
        if len(parts) == 2 and parts[0] == "transcript":
            pdir = DATA / parts[1]
            if not pdir.exists():
                return self._json({"error": "Not found"}, 404)
            words = load_json(pdir, "words.json", [])
            return self._json({"words": words})
        if len(parts) == 2 and parts[0] == "render":
            with LOCK:
                job = dict(JOBS.get(parts[1], {}))
            return self._json(job or {"error": "Job not found"}, 404 if not job else 200)
        if len(parts) == 3 and parts[0] == "output":
            f = DATA / parts[1] / parts[2]
            if f.parent.parent == DATA and f.is_file():
                dl = qs.get("download", ["0"])[0] == "1"
                return self._stream(f, f"clipzy-{parts[1]}-{f.name}" if dl else "")
            return self._json({"error": "Not found"}, 404)
        if len(parts) == 2 and parts[0] == "logo":
            f = DATA / parts[1] / "logo.png"
            return self._stream(f) if f.is_file() else self._json({"error": "Not found"}, 404)
        self._json({"error": "Not found"}, 404)

    def do_POST(self):
        u = urlparse(self.path)
        parts = [p for p in unquote(u.path).split("/") if p]
        if not parts or parts[0] != "api":
            return self._json({"error": "Not found"}, 404)
        p = parts[1:]

        # ---------------- real accounts / credits / payments ----------------
        try:
            if p == ["auth", "signup"]:
                if not self._origin_ok():
                    raise accounts.AccountError("Origin verify nahi hua", 403)
                b = self._json_body()
                u = accounts.signup(b.get("name", ""), b.get("email", ""), b.get("password", ""))
                tok = accounts.session_create(u["id"])
                return self._json({"user": u, "ok": True},
                                  extra={"Set-Cookie": self._cookie(tok, accounts.SESSION_DAYS * 86400)})
            if p == ["auth", "login"]:
                if not self._origin_ok():
                    raise accounts.AccountError("Origin verify nahi hua", 403)
                b = self._json_body()
                u = accounts.login(b.get("email", ""), b.get("password", ""))
                tok = accounts.session_create(u["id"])
                return self._json({"user": u, "ok": True},
                                  extra={"Set-Cookie": self._cookie(tok, accounts.SESSION_DAYS * 86400)})
            if p == ["auth", "logout"]:
                accounts.session_delete(self._session_token())
                return self._json({"ok": True}, extra={"Set-Cookie": self._cookie("", 0)})
            if p in (["billing", "webhook"], ["billing", "webhook", "cashfree"]):
                return self._billing_webhook(self._body())
            if p == ["billing", "order"]:
                u = self._require_user()
                b = self._json_body()
                plan = str(b.get("plan", ""))
                provider = str(b.get("provider") or accounts.active_provider()).lower()
                if provider == "cashfree":
                    return self._json(accounts.cashfree_order(
                        u["id"], plan, b.get("phone", ""), self._public_url() + "/?billing=cashfree"))
                if provider == "razorpay":
                    return self._json(accounts.razorpay_order(u["id"], plan))
                raise accounts.AccountError("Payment provider configured nahi hai (Cashfree / Razorpay keys nahi hain). Free studio unlimited chal raha hai.", 503)
            if p == ["billing", "verify"]:
                u = self._require_user()
                b = self._json_body()
                oid = str(b.get("order_id") or b.get("razorpay_order_id") or "")
                o = accounts.order_get(oid)
                if not o or o["user_id"] != u["id"]:
                    raise accounts.AccountError("Order is user se match nahi karta", 403)
                if str(b.get("provider") or o.get("provider") or "").lower() == "cashfree":
                    st = accounts.cashfree_order_status(oid)
                    if st.get("order_status") != "PAID" or abs(float(st.get("order_amount", 0)) - o["amount"] / 100) > 0.01:
                        raise accounts.AccountError("Cashfree order PAID verify nahi hua", 400)
                    accounts.order_paid(oid, str(st.get("cf_payment_id") or oid), "cashfree")
                    return self._json({"ok": True, "user": accounts.user_by_id(u["id"]),
                                       "credits": o["credits"], "provider": "cashfree"})
                pid_r, sig = str(b.get("razorpay_payment_id", "")), str(b.get("razorpay_signature", ""))
                if not accounts.verify_payment_signature(oid, pid_r, sig):
                    raise accounts.AccountError("Payment signature verify nahi hua", 400)
                pay = accounts.razorpay_payment(pid_r)
                if pay.get("order_id") != oid or pay.get("amount") != o["amount"] or pay.get("status") != "captured":
                    raise accounts.AccountError("Razorpay payment captured verify nahi hua", 400)
                accounts.order_paid(oid, pid_r, "razorpay")
                return self._json({"ok": True, "user": accounts.user_by_id(u["id"]),
                                   "credits": o["credits"], "provider": "razorpay"})
            if p == ["ads", "complete"]:
                u = self._require_user()
                b = self._json_body()
                if not accounts.verify_ad_token(u["id"], b.get("token", ""), b.get("ts", "")):
                    raise accounts.AccountError("Ad reward token invalid ya expire ho gaya", 403)
                added, left = accounts.ad_claim(u["id"])
                return self._json({"ok": True, "credits_added": added, "remaining_today": left,
                                   "user": accounts.user_by_id(u["id"])})
            if p == ["credits", "use"]:
                u = self._require_user()
                b = self._json_body()
                amt = int(b.get("amount", 1))
                if amt < 1 or amt > 10:
                    raise accounts.AccountError("Amount 1..10 hona chahiye", 400)
                bal = accounts.credit(u["id"], -amt, str(b.get("reason", "Credit use"))[:80])
                return self._json({"ok": True, "credits": bal})
        except accounts.AccountError as e:
            return self._json({"error": str(e)}, e.code)
        except urllib.error.HTTPError as e:
            return self._json({"error": "Payment API error: " + str(e.code)}, 502)
        except Exception as e:
            return self._json({"error": str(e)[:300]}, 400)

        if p == ["publish", "connect"]:
            if not OWNER_KEY:
                return self._json({"error": "Public site par token save band hai. Apni private instance par CLIPZY_OWNER_KEY set karo (public demo safe)."}, 403)
            body = self._json_body()
            if body.get("owner_key") != OWNER_KEY:
                return self._json({"error": "Owner key galat hai"}, 403)
            return self._json(publish.save_tokens(body))

        if len(p) == 2 and p[0] == "publish":
            if not OWNER_KEY:
                return self._json({"error": "Auto-post is disabled on the public demo. Self-host with CLIPZY_OWNER_KEY + your own API tokens."}, 403)
            body = self._json_body()
            if body.get("owner_key") != OWNER_KEY:
                return self._json({"error": "Owner key galat hai"}, 403)
            platform = p[1]
            if platform not in publish.PLATFORMS:
                return self._json({"error": "Unknown platform"}, 400)
            pid = re.sub(r"[^a-f0-9]", "", str(body.get("pid", "")))
            fname = str(body.get("filename", ""))
            f = DATA / pid / fname if pid and re.fullmatch(r"(clip|mix)_[a-f0-9]+\.mp4", fname) else None
            if not f or not f.is_file() or f.parent.parent != DATA:
                return self._json({"error": "Rendered MP4 not found — pehle clip render karo"}, 404)
            try:
                res = publish.publish(platform, f, body.get("viral") or None, self._public_url())
                return self._json({"ok": True, "platform": platform, "result": res})
            except Exception as e:
                return self._json({"error": str(e)[:400]}, 400)

        if p == ["competitors"]:
            body = self._json_body()
            raw = body.get("urls") or body.get("text") or ""
            inputs = raw if isinstance(raw, list) else [x.strip() for x in str(raw).splitlines() if x.strip()]
            cookies = str(COOKIES_FILE) if COOKIES_FILE.is_file() and COOKIES_FILE.stat().st_size > 20 else None
            try:
                return self._json(competitors.analyze(inputs, limit=int(body.get("limit", 20)), cookies=cookies))
            except Exception as e:
                return self._json({"error": str(e)[:400]}, 400)

        if len(p) == 2 and p[0] == "viral":
            pid = p[1]
            if pid not in PROJECTS and not (DATA / pid).exists():
                return self._json({"error": "Not found"}, 404)
            proj = PROJECTS.get(pid, {})
            body = self._json_body()
            words = proj.get("words") or load_json(DATA / pid, "words.json", [])
            moments = proj.get("moments") or load_json(DATA / pid, "analysis.json", {}).get("moments", [])
            start = float(body.get("start", 0))
            end = float(body.get("end", start + 20))
            moment = body.get("moment")
            if not moment:
                moment = next((m for m in moments if abs(float(m.get("start", 0)) - start) < 1.5), None)
            return self._json(viral.generate(words, moment=moment,
                                             title=body.get("title") or proj.get("title", ""),
                                             start=start, end=end,
                                             extra_hashtags=body.get("hashtags") or []))

        if p == ["cookies"]:
            body = self._json_body()
            text = str(body.get("text") or "").strip()
            if body.get("clear"):
                COOKIES_FILE.unlink(missing_ok=True)
                return self._json({"loaded": False})
            if not text or "# Netscape HTTP Cookie File" not in text and "\t" not in text:
                return self._json({"error": "Netscape cookies.txt content daalo"}, 400)
            COOKIES_FILE.write_text(text, encoding="utf-8")
            os.chmod(COOKIES_FILE, 0o600)
            return self._json({"loaded": True})

        if p == ["projects"]:
            body = self._json_body()
            url = str(body.get("url", "")).strip()
            if not url.startswith(("http://", "https://")):
                return self._json({"error": "Valid video URL daalo (https://...)"}, 400)
            pid, pdir = new_project()
            update(pid, title=url[:100])
            threading.Thread(target=download_job, args=(pid, pdir, url), daemon=True).start()
            return self._json({"id": pid, "status": "downloading"})

        if p == ["upload"]:
            name = unquote(self.headers.get("X-Filename", "video.mp4"))
            ext = Path(name).suffix.lower()
            if ext not in {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi",
                           ".mp3", ".wav", ".m4a", ".aac", ".ogg"}:
                ext = ".mp4"
            pid, pdir = new_project()
            src = pdir / ("source" + ext)
            data = self._body()
            if len(data) < 100:
                return self._json({"error": "Empty file"}, 400)
            src.write_bytes(data)
            update(pid, title=Path(name).name)
            threading.Thread(target=analyze_job, args=(pid, pdir, src), daemon=True).start()
            return self._json({"id": pid, "status": "analyzing"})

        if len(p) == 2 and p[0] == "extra":
            # Secondary asset: reaction.mp4, voiceover.wav/webm/mp3, bg_image.png/jpg
            pid = p[1]
            pdir = DATA / pid
            if not pdir.exists():
                return self._json({"error": "Not found"}, 404)
            name = Path(unquote(self.headers.get("X-Filename", ""))).name
            if name == "reaction.mp4":
                target = "reaction.mp4"
            elif name.startswith("voiceover"):
                target = "voiceover" + Path(name).suffix.lower()
            elif name.startswith("bg_image"):
                target = "bg_image" + Path(name).suffix.lower()
            elif name == "logo.png":
                target = "logo.png"
            else:
                return self._json({"error": "Allowed: reaction.mp4, voiceover.*, bg_image.*, logo.png"}, 400)
            data = self._body()
            if not data or len(data) > 80_000_000:
                return self._json({"error": "File empty or >80MB"}, 400)
            (pdir / target).write_bytes(data)
            return self._json({"ok": True, "file": target})

        if len(p) >= 2 and p[0] == "analyze":
            pid = p[1]
            pdir = DATA / pid
            src = find_source(pdir)
            if not src:
                return self._json({"error": "Source missing"}, 404)
            body = self._json_body()
            sec_to = body.get("section_to")
            threading.Thread(target=analyze_job, args=(pid, pdir, src,
                float(body.get("clip_len", 25)), int(body.get("max_clips", 6)),
                float(body.get("section_from", 0)),
                float(sec_to) if sec_to not in (None, "") else None), daemon=True).start()
            return self._json({"ok": True})

        if len(p) == 2 and p[0] == "transcript":
            pid = p[1]
            pdir = DATA / pid
            if not pdir.exists():
                return self._json({"error": "Not found"}, 404)
            body = self._json_body()
            text = str(body.get("text") or "")
            words = body.get("words")
            if not words:
                words = pipeline.parse_subtitles(text)
            if not words:
                return self._json({"error": "No timed words found. SRT/VTT paste karo ya Whisper se transcribe karo."}, 400)
            save_json(pdir, "words.json", words)
            update(pid, words=words)
            return self._json({"count": len(words), "words": words[:20]})

        if len(p) == 2 and p[0] == "transcribe":
            pid = p[1]
            pdir = DATA / pid
            src = find_source(pdir)
            if not src:
                return self._json({"error": "Source missing"}, 404)
            body = self._json_body()
            try:
                with ASR_LOCK:
                    words = transcribe.transcribe(src, max_seconds=float(body.get("max_seconds", 600)),
                                                  language=str(body.get("lang") or ""))
            except Exception as e:
                return self._json({"error": "Whisper failed: " + str(e)[:200]}, 500)
            if not words:
                return self._json({"error": "Speech detect nahi hua"}, 400)
            save_json(pdir, "words.json", words)
            update(pid, words=words)
            return self._json({"count": len(words), "words": words[:20]})

        if len(p) == 2 and p[0] == "bookmarks":
            pid = p[1]
            pdir = DATA / pid
            if not pdir.exists():
                return self._json({"error": "Not found"}, 404)
            body = self._json_body()
            ids = [str(x) for x in (body.get("ids") or [])][:50]
            save_json(pdir, "bookmarks.json", ids)
            return self._json({"ids": ids})

        if p == ["compile"]:
            body = self._json_body()
            items = body.get("files") or []
            files = []
            for it in items[:12]:
                pid = re.sub(r"[^a-f0-9]", "", str(it.get("pid", "")))
                fname = str(it.get("filename", ""))
                if pid and re.fullmatch(r"(clip|mix)_[a-f0-9]+\.mp4", fname):
                    f = DATA / pid / fname
                    if f.is_file() and f.parent.parent == DATA:
                        files.append(f)
            if len(files) < 2:
                return self._json({"error": "Compilation ke liye 2+ rendered clips select karo"}, 400)
            out_pid = files[0].parent.name
            job_id = uuid.uuid4().hex[:8]
            out = files[0].parent / f"mix_{job_id}.mp4"
            with LOCK:
                JOBS[job_id] = {"id": job_id, "project": out_pid, "status": "queued",
                                "progress": 0, "stage": "Queued"}
            threading.Thread(target=compile_job,
                             args=(job_id, files, str(body.get("transition", "fade")), out, out_pid),
                             daemon=True).start()
            return self._json({"job": job_id})

        if len(p) == 2 and p[0] == "render":
            pid = p[1]
            pdir = DATA / pid
            src = find_source(pdir)
            if not src:
                return self._json({"error": "Source missing"}, 404)
            settings = self._json_body()
            job_id = uuid.uuid4().hex[:8]
            u = self._auth_user()
            use_credits = bool(u and settings.get("use_credits"))
            with LOCK:
                JOBS[job_id] = {"id": job_id, "project": pid, "status": "queued", "progress": 0,
                                "stage": "Queued", "user": u["id"] if u else "",
                                "use_credits": use_credits}
            threading.Thread(target=render_job, args=(job_id, pid, pdir, src, settings), daemon=True).start()
            return self._json({"job": job_id})

        if len(p) == 2 and p[0] == "logo":
            pid = p[1]
            pdir = DATA / pid
            if not pdir.exists():
                return self._json({"error": "Not found"}, 404)
            data = self._body()
            if data and len(data) < 2_000_000:
                (pdir / "logo.png").write_bytes(data)
                return self._json({"ok": True})
            return self._json({"error": "PNG under 2MB required"}, 400)

        self._json({"error": "Not found"}, 404)


if __name__ == "__main__":
    music.ensure_tracks(MUSIC_DIR)
    port = int(os.environ.get("PORT", "8787"))
    host = os.environ.get("HOST", "0.0.0.0")
    print(f"Clipzy Studio running: http://{host}:{port}", flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()
