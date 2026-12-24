"""Analyze public competitor channels/profiles to extract trend signals.

Uses yt-dlp's flat-playlist metadata mode (no video download) for YouTube
channels/shorts and other supported profiles, plus ytsearch for topic queries.
"""
from __future__ import annotations

import json
import re
import statistics
import subprocess
from collections import Counter
from urllib.parse import urlparse

STOP = {
    "the", "a", "an", "and", "or", "but", "if", "of", "to", "in", "on", "at", "for", "with",
    "is", "are", "was", "were", "be", "it", "this", "that", "my", "your", "i", "you", "we",
    "they", "he", "she", "me", "so", "very", "just", "like", "really", "all", "one", "new",
    "ka", "ki", "ke", "mein", "hai", "hain", "aur", "ya", "ko", "se", "par", "bhi", "nahi",
    "ho", "kar", "ek", "yeh", "woh", "video", "shorts", "reels", "part", "ep",
}


def normalize(raw: str) -> str:
    """Accept @handle, channel URL, playlist URL, hashtag or topic query."""
    s = (raw or "").strip()
    if not s:
        return ""
    if s.startswith("@"):
        return "https://www.youtube.com/" + s.split()[0] + "/shorts"
    if s.startswith("#"):
        return "ytsearch15:" + s
    if "youtube.com/" in s or "youtu.be/" in s:
        if "/@" in s and not any(x in s for x in ("/shorts", "/videos", "/streams")):
            return s.rstrip("/") + "/shorts"
        return s
    if "http://" in s or "https://" in s:
        return s
    if " " in s:
        return "ytsearch15:" + s
    # bare username via ytsearch as fallback
    return "ytsearch15:" + s


def _fetch(url: str, limit: int, cookies: str | None) -> list[dict]:
    cmd = [
        "yt-dlp", "--flat-playlist", "--dump-json", "--no-playlist", "--skip-download",
        "--playlist-end", str(limit), "--js-runtimes", "node",
        "--extractor-args", "youtube:player_client=tv_embedded,android_vr,mweb",
    ]
    if cookies:
        cmd += ["--cookies", cookies]
    cmd.append(url)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=150)
    out = []
    for line in (p.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        out.append({
            "title": d.get("title") or "",
            "views": int(d.get("view_count") or 0),
            "likes": int(d.get("like_count") or 0),
            "duration": float(d.get("duration") or 0),
            "date": d.get("upload_date") or "",
            "channel": d.get("channel") or d.get("uploader") or "",
            "url": d.get("url") or d.get("webpage_url") or "",
            "tags": [t for t in (d.get("tags") or []) if isinstance(t, str)][:12],
            "id": d.get("id") or "",
        })
    if not out and p.returncode != 0:
        err = (p.stderr or p.stdout or "Fetch failed").strip()[-400:]
        raise RuntimeError(err)
    return out


def analyze(inputs: list[str], limit: int = 20, cookies: str | None = None) -> dict:
    urls = [normalize(x) for x in inputs if normalize(x)]
    if not urls:
        raise ValueError("Competitor channel/handle URL ya topic daalo")
    items: list[dict] = []
    errors: list[str] = []
    for u in urls[:5]:
        try:
            items.extend(_fetch(u, limit, cookies))
        except Exception as e:
            errors.append(f"{u[:60]}: {str(e)[-180:]}")
    if not items:
        msg = " | ".join(errors) or "Koi public video nahi mila"
        if "not a bot" in msg.lower():
            msg = "YouTube ne cloud IP ko block kiya hai → 🔑 YouTube cookies upload karo ya doosra public profile link try karo. " + msg[:200]
        raise RuntimeError(msg)

    # Deduplicate by id/title
    seen, rows = set(), []
    for it in items:
        k = it.get("id") or it["title"].lower()
        if k and k in seen:
            continue
        seen.add(k)
        if it["title"]:
            rows.append(it)
    if not rows:
        raise RuntimeError("Public titles nahi mil sakte (private ya age-restricted?)")

    words = Counter()
    bigrams = Counter()
    tags = Counter()
    for r in rows:
        toks = [re.sub(r"[^a-zA-Z0-9\u0900-\u097F]", "", w).lower()
                for w in r["title"].split()]
        toks = [t for t in toks if len(t) >= 3 and t not in STOP]
        words.update(set(toks))
        bigrams.update({" ".join(toks[i:i + 2]) for i in range(len(toks) - 1)})
        for t in r.get("tags", []):
            t = t.strip().lower()
            if t and len(t) <= 40:
                tags["#" + re.sub(r"[^a-zA-Z0-9\u0900-\u097F]", "", t)] += 1
        for h in re.findall(r"#[\w\u0900-\u097F]+", r["title"]):
            tags[h.lower()] += 1

    durations = [r["duration"] for r in rows if r["duration"] > 0]
    ranked = sorted(rows, key=lambda r: r["views"], reverse=True)
    top = ranked[:max(3, len(ranked) // 2)]
    top_durations = [r["duration"] for r in top if r["duration"] > 0]
    ideal = round(statistics.median(top_durations), 1) if top_durations else 20.0
    ideal = max(8.0, min(60.0, ideal))

    patterns = []
    titles_top = [r["title"].lower() for r in top]
    if any("?" in t for t in titles_top):
        patterns.append("Question hooks ('Why / Kaise / Kya...') top videos mein common hain")
    if any(re.search(r"\b\d+\b", t) for t in titles_top):
        patterns.append("Numbered hooks ('3 tips', '1 trick') zyada click late hain")
    if any("!" in t for t in titles_top):
        patterns.append("High-energy exclamation titles engagement badhate hain")
    if sum(1 for r in top if 0 < r["duration"] <= 60) >= max(1, len(top) // 2):
        patterns.append("Short-form (≤60s) dominance — tight 8–25s clips best hain")
    if not patterns:
        patterns.append("Clear topic-first titles + pehle 3 sec mein visual hook rakho")

    top_hashtags = [t for t, _ in tags.most_common(10)]
    top_keywords = [w.capitalize() for w, _ in words.most_common(10)]
    if not top_hashtags:
        top_hashtags = ["#" + re.sub(r"[^a-zA-Z0-9\u0900-\u097F]", "", k).lower()
                        for k in top_keywords[:6]
                        if len(re.sub(r"[^a-zA-Z0-9\u0900-\u097F]", "", k)) >= 4]
    top_phrases = [p for p, _ in bigrams.most_common(6) if p.strip()]

    suggestions = {
        "clip_length": f"{int(ideal)}s se {min(60, int(ideal) + 8)}s",
        "hashtags": top_hashtags[:8],
        "keywords": top_keywords[:6],
        "hook_style": patterns[0],
        "caption_style": "hype" if any("!" in t for t in titles_top) else "karaoke",
        "posting_tip": "Top competitors ki posting times dekho; 7–9 PM ya 12–2 PM pehle try karo",
    }
    return {
        "sources": urls,
        "count": len(rows),
        "top_keywords": top_keywords,
        "top_phrases": top_phrases,
        "top_hashtags": top_hashtags,
        "patterns": patterns,
        "ideal_duration": ideal,
        "suggestions": suggestions,
        "best_videos": [{
            "title": r["title"][:110], "views": r["views"],
            "duration": round(r["duration"], 1), "channel": r["channel"],
            "url": r["url"] or ("https://www.youtube.com/watch?v=" + r["id"] if r["id"] else ""),
        } for r in ranked[:8]],
        "errors": errors,
    }
