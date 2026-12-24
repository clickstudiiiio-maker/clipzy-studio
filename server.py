#!/usr/bin/env python3
"""Clipzy Studio — real Chrome-runnable AI-style clipping workspace.
Uses yt-dlp + ffmpeg + libass. No third-party Python packages.
"""
from __future__ import annotations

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
from urllib.parse import parse_qs, unquote, urlparse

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
MUSIC_DIR = DATA / "music"
COOKIES_FILE = DATA / "youtube_cookies.txt"
OWNER_KEY = os.environ.get("CLIPZY_OWNER_KEY", "")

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


def analyze_job(pid: str, pdir: Path, src: Path, clip_len: float = 25.0, max_clips: int = 6):
    update(pid, status="analyzing", stage="Reading audio energy & visual motion...", progress=78, source=src.name)
    try:
        result = pipeline.analyze(src, clip_len=clip_len, max_clips=max_clips)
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
    try:
        with LOCK:
            JOBS[job_id]["status"] = "rendering"
            JOBS[job_id]["stage"] = "Rendering MP4 with ffmpeg..."
        out = pdir / f"clip_{job_id}.mp4"
        music_id = settings.get("music_id") or ""
        music_path = MUSIC_DIR / f"{music_id}.wav" if music_id and re.fullmatch(r"[a-z0-9_]+", music_id) else None
        logo_path = pdir / "logo.png" if (pdir / "logo.png").exists() else None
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
            music=music_path if music_path and music_path.exists() else None,
            music_volume=float(settings.get("music_volume", 0.22)),
            hook=str(settings.get("hook", ""))[:100],
            logo=logo_path,
            progress_cb=prog,
        )
        pack = viral.generate(
            PROJECTS[pid].get("words") or [],
            moment=next((m for m in PROJECTS[pid].get("moments", [])
                         if abs(float(m.get("start", 0)) - float(settings.get("start", 0))) < 1.5), None),
            title=PROJECTS[pid].get("title", ""),
            start=float(settings.get("start", 0)), end=float(settings.get("end", 20)),
        )
        with LOCK:
            JOBS[job_id].update(status="done", progress=100, stage="Ready",
                                url=f"/api/output/{pid}/{out.name}", filename=out.name,
                                viral=pack)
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
        self.send_header("Cache-Control", "no-store")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n > 0 else b""

    def _json_body(self) -> dict:
        try:
            return json.loads(self._body().decode("utf-8") or "{}")
        except Exception:
            return {}

    def _stream(self, path: Path, download_name: str = ""):
        if not path.exists() or not path.is_file():
            return self._json({"error": "Not found"}, 404)
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        size = path.stat().st_size
        rng = self.headers.get("Range")
        extra = {"Accept-Ranges": "bytes"}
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
            self.send_header("Accept-Ranges", "bytes")
            if download_name:
                self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
            self.end_headers()
            if self.command != "HEAD":
                with path.open("rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(65536, remaining))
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

        if not parts or path == "/":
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
            return self._stream(src) if src else self._json({"error": "No source"}, 404)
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
            f = DATA / pid / fname if pid and re.fullmatch(r"clip_[a-f0-9]+\.mp4", fname) else None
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
                                             start=start, end=end))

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
            if ext not in {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi"}:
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

        if len(p) >= 2 and p[0] == "analyze":
            pid = p[1]
            pdir = DATA / pid
            src = find_source(pdir)
            if not src:
                return self._json({"error": "Source missing"}, 404)
            body = self._json_body()
            threading.Thread(target=analyze_job, args=(pid, pdir, src,
                float(body.get("clip_len", 25)), int(body.get("max_clips", 6))), daemon=True).start()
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
                    words = transcribe.transcribe(src, max_seconds=float(body.get("max_seconds", 600)))
            except Exception as e:
                return self._json({"error": "Whisper failed: " + str(e)[:200]}, 500)
            if not words:
                return self._json({"error": "Speech detect nahi hua"}, 400)
            save_json(pdir, "words.json", words)
            update(pid, words=words)
            return self._json({"count": len(words), "words": words[:20]})

        if len(p) == 2 and p[0] == "render":
            pid = p[1]
            pdir = DATA / pid
            src = find_source(pdir)
            if not src:
                return self._json({"error": "Source missing"}, 404)
            settings = self._json_body()
            job_id = uuid.uuid4().hex[:8]
            with LOCK:
                JOBS[job_id] = {"id": job_id, "project": pid, "status": "queued", "progress": 0, "stage": "Queued"}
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
