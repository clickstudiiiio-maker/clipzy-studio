"""Official social-media API connectors for Clipzy Studio.

No scraping, no password automation. Each platform uses its official OAuth
access token supplied by the owner in /publish-setup (stored locally, 0600).
Public endpoints:
  YouTube Data API v3 (resumable upload)
  Instagram Graph API (Reels container + publish)
  TikTok Content Posting API v2 (direct post)
  X API v2 (chunked media upload + tweet)
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

DATA = Path(os.environ.get("CLIPZY_DATA", str(Path(os.environ.get("TMPDIR", "/tmp")) / "clipzy-studio-data")))
TOKEN_FILE = DATA / "publish_tokens.json"
PLATFORMS = ("youtube", "instagram", "tiktok", "x")


def load_tokens() -> dict:
    if TOKEN_FILE.is_file():
        try:
            return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_tokens(data: dict) -> dict:
    merged = load_tokens()
    for k in PLATFORMS:
        if k in data and isinstance(data[k], dict):
            merged[k] = data[k]
        elif data.get("clear") == k:
            merged.pop(k, None)
    plat = data.get("platform")
    if plat in PLATFORMS:
        if data.get("clear") == plat or not str(data.get("access_token", "")).strip():
            merged.pop(plat, None)
        else:
            cfg = {"access_token": str(data["access_token"]).strip()}
            extra = str(data.get("extra_value", "")).strip()
            if plat == "instagram" and extra:
                cfg["ig_user_id"] = extra
            elif extra:
                cfg["refresh_token"] = extra
            merged[plat] = cfg
    TOKEN_FILE.write_text(json.dumps(merged, indent=1), encoding="utf-8")
    os.chmod(TOKEN_FILE, 0o600)
    return status()


def status() -> dict:
    t = load_tokens()
    return {"connected": {p: bool(t.get(p) and t[p].get("access_token")) for p in PLATFORMS},
            "configured_count": sum(1 for p in PLATFORMS if t.get(p) and t[p].get("access_token"))}


def _req(method: str, url: str, headers: dict | None = None, data: bytes | None = None,
         timeout: int = 120) -> tuple[int, bytes]:
    r = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as x:
            return x.status, x.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _jpost(url: str, obj: dict, headers: dict | None = None) -> dict:
    h = {"Content-Type": "application/json", **(headers or {})}
    code, body = _req("POST", url, h, json.dumps(obj).encode())
    try:
        d = json.loads(body)
    except Exception:
        d = {"raw": body.decode(errors="ignore")[:400]}
    if code >= 300:
        raise RuntimeError(f"HTTP {code}: {d.get('error', d)}"[:400])
    return d


def _bearer(tokens: dict, platform: str) -> str:
    cfg = tokens.get(platform) or {}
    tok = cfg.get("access_token")
    if not tok:
        raise RuntimeError(f"{platform} access_token set nahi hai — /publish-setup dekho")
    return str(tok)


def _caption(pack: dict | None, extra: str = "") -> str:
    p = pack or {}
    text = "\n".join(x for x in [p.get("hook", ""), p.get("description", ""),
                                 " ".join(p.get("hashtags", [])), extra] if x).strip()
    return text[:2200]


def _chunks(path: Path, size: int):
    with path.open("rb") as f:
        while True:
            b = f.read(size)
            if not b:
                break
            yield b


def post_youtube(tokens: dict, video: Path, pack: dict | None, public_url: str = "") -> dict:
    tok = _bearer(tokens, "youtube")
    size = video.stat().st_size
    meta = {
        "snippet": {
            "title": (pack or {}).get("title", "Clipzy short")[:100],
            "description": _caption(pack)[:5000],
            "tags": [h.lstrip("#") for h in (pack or {}).get("hashtags", [])][:15],
            "categoryId": "22",
        },
        "status": {"privacyStatus": "private"},
    }
    r = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        data=json.dumps(meta).encode(), method="POST",
        headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"})
    try:
        with urllib.request.urlopen(r, timeout=60) as x:
            loc = x.headers.get("Location")
    except urllib.error.HTTPError as e:
        raise RuntimeError("YouTube init failed: " + e.read().decode(errors="ignore")[:300])
    if not loc:
        raise RuntimeError("YouTube ne upload URL nahi diya (token/scope check karo)")
    # Single PUT (small clips) or resumable chunked
    CHUNK = 8 * 1024 * 1024
    start = 0
    with video.open("rb") as f:
        while start < size:
            b = f.read(CHUNK)
            end = start + len(b) - 1
            c, resp = _req("PUT", loc,
                {"Content-Length": str(len(b)), "Content-Range": f"bytes {start}-{end}/{size}",
                 "Content-Type": "video/mp4"}, b, timeout=300)
            if c in (200, 201):
                return json.loads(resp)
            if c == 308:
                start = end + 1
                continue
            raise RuntimeError("YouTube upload failed: " + resp.decode(errors="ignore")[:300])
    raise RuntimeError("YouTube upload incomplete")


def post_instagram(tokens: dict, video: Path, pack: dict | None, public_url: str) -> dict:
    tok = _bearer(tokens, "instagram")
    cfg = tokens.get("instagram") or {}
    ig_id = cfg.get("ig_user_id")
    if not ig_id:
        raise RuntimeError("Instagram ig_user_id set nahi hai — /publish-setup dekho")
    if not public_url.startswith("https://"):
        raise RuntimeError("Instagram ko publicly reachable HTTPS video URL chahiye (Render public link)")
    video_url = public_url.rstrip("/") + f"/api/output/{video.parent.name}/{video.name}"
    if cfg.get("video_url"):  # optional override for an external public HTTPS host
        video_url = cfg["video_url"]
    container = _jpost(
        f"https://graph.facebook.com/v21.0/{ig_id}/media",
        {"media_type": "REELS", "video_url": video_url, "caption": _caption(pack),
         "share_to_feed": "true", "access_token": tok})
    cid = container.get("id")
    if not cid:
        raise RuntimeError("Instagram container nahi bana: " + str(container)[:300])
    for _ in range(20):
        st = _jpost("https://graph.facebook.com/v21.0/" + cid,
                    {"fields": "status_code", "access_token": tok})
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") == "ERROR":
            raise RuntimeError("Instagram processing error")
        time.sleep(3)
    return _jpost(f"https://graph.facebook.com/v21.0/{ig_id}/media_publish",
                  {"creation_id": cid, "access_token": tok})


def post_tiktok(tokens: dict, video: Path, pack: dict | None, public_url: str = "") -> dict:
    tok = _bearer(tokens, "tiktok")
    size = video.stat().st_size
    p = pack or {}
    init = _jpost("https://open.tiktokapis.com/v2/post/publish/video/init/",
        {"post_info": {"title": (p.get("title") or "Clipzy reel")[:150],
                       "privacy_level": "PUBLIC_TO_EVERYONE",
                       "disable_comment": False, "auto_add_music": True},
         "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                         "chunk_size": size, "total_chunk_count": 1}},
        {"Authorization": "Bearer " + tok})
    data = init.get("data") or {}
    up_url, pub_id = data.get("upload_url"), data.get("publish_id")
    if not up_url:
        raise RuntimeError("TikTok upload URL nahi mila: " + str(init)[:300])
    code, resp = _req("PUT", up_url,
        {"Content-Type": "video/mp4", "Content-Range": f"bytes 0-{size - 1}/{size}"},
        video.read_bytes(), timeout=300)
    if code >= 300:
        raise RuntimeError("TikTok PUT failed: " + resp.decode(errors="ignore")[:300])
    for _ in range(15):
        c, b = _req("POST", "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
                    {"Authorization": "Bearer " + tok, "Content-Type": "application/json"},
                    json.dumps({"publish_id": pub_id}).encode(), timeout=30)
        st = json.loads(b)
        if st.get("data", {}).get("status") == "PUBLISH_COMPLETE":
            return st
        if st.get("data", {}).get("status") == "FAILED":
            raise RuntimeError("TikTok publish failed: " + str(st)[:300])
        time.sleep(3)
    return {"publish_id": pub_id, "status": "PROCESSING"}


def post_x(tokens: dict, video: Path, pack: dict | None, public_url: str = "") -> dict:
    tok = _bearer(tokens, "x")
    auth = {"Authorization": "Bearer " + tok}
    size = video.stat().st_size
    c, b = _req("POST", "https://upload.twitter.com/1.1/media/upload.json",
                {**auth, "Content-Type": "application/x-www-form-urlencoded"},
                f"command=INIT&total_bytes={size}&media_type=video/mp4&media_category=tweet_video".encode())
    if c >= 300:
        raise RuntimeError("X media INIT failed: " + b.decode(errors="ignore")[:300])
    mid = json.loads(b)["media_id_string"]
    CHUNK = 4 * 1024 * 1024
    for i, chunk in enumerate(_chunks(video, CHUNK)):
        boundary = "clipzyboundary"
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"media\"\r\n"
                f"Content-Type: application/octet-stream\r\n\r\n").encode() + chunk + f"\r\n--{boundary}--\r\n".encode()
        from urllib.parse import urlencode
        params = urlencode({"command": "APPEND", "media_id": mid, "segment_index": i})
        c, b = _req("POST", "https://upload.twitter.com/1.1/media/upload.json?" + params,
                    {**auth, "Content-Type": f"multipart/form-data; boundary={boundary}"}, body)
        if c >= 300:
            raise RuntimeError("X APPEND failed: " + b.decode(errors="ignore")[:300])
    c, b = _req("POST", "https://upload.twitter.com/1.1/media/upload.json",
                {**auth, "Content-Type": "application/x-www-form-urlencoded"},
                f"command=FINALIZE&media_id={mid}".encode())
    if c >= 300:
        raise RuntimeError("X FINALIZE failed: " + b.decode(errors="ignore")[:300])
    return _jpost("https://api.twitter.com/2/tweets",
                  {"text": _caption(pack)[:280], "media": {"media_ids": [mid]}}, auth)


def publish(platform: str, video: Path, pack: dict | None, public_url: str = "") -> dict:
    tokens = load_tokens()
    fn = {"youtube": post_youtube, "instagram": post_instagram,
          "tiktok": post_tiktok, "x": post_x}.get(platform)
    if not fn:
        raise ValueError("Unsupported platform")
    return fn(tokens, video, pack, public_url)
