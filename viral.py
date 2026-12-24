"""Deterministic Hinglish viral caption pack generator (no paid API required).

Uses the auto-transcribed words, detected moment tag/score and source title to
produce a hook, title, description, hashtags and a ready-to-post caption.
"""
from __future__ import annotations

import re
from collections import Counter

STOP = {
    "the", "a", "an", "and", "or", "but", "if", "of", "to", "in", "on", "at", "for", "with",
    "is", "are", "was", "were", "be", "been", "being", "it", "this", "that", "these", "those",
    "i", "you", "he", "she", "we", "they", "me", "him", "her", "us", "them", "my", "your",
    "his", "our", "their", "so", "very", "just", "like", "really", "about", "have", "has", "had",
    "do", "does", "did", "will", "would", "can", "could", "should", "from", "up", "out", "now",
    "then", "there", "here", "what", "when", "where", "why", "how", "all", "one", "some", "get",
    "got", "ka", "ki", "ke", "mein", "hai", "hain", "tha", "thi", "the", "aur", "ya", "ko", "se",
    "par", "liye", "bhi", "nahi", "na", "ho", "hota", "hoti", "kar", "karta", "karti", "gaya",
    "gayi", "raha", "rahi", "dono", "ek", "yeh", "woh", "tum", "hum", "apne", "apni", "sab",
}

TAG_META = {
    "peak": ("🔥 Is moment ka energy peak Pakad liya", ["#viral", "#trending", "#fyp", "#reels", "#shorts"]),
    "action": ("⚡ Full action, zero skip", ["#viral", "#fyp", "#reels", "#shorts", "#trending"]),
    "dialogue": ("🗣 Ye line sunke rukna mushkil hoga", ["#viral", "#relatable", "#reels", "#shorts", "#fyp"]),
    "emotion": ("💥 Emotion ka asli punch", ["#viral", "#feelings", "#reels", "#shorts", "#fyp"]),
    "motion": ("🎬 Frame-by-frame dekhein", ["#viral", "#cinematic", "#reels", "#shorts", "#fyp"]),
    "hook": ("🎯 Pehle 3 second mein hook", ["#viral", "#hook", "#reels", "#shorts", "#fyp"]),
}

GENERIC = ["#clipzy", "#viralfyp", "#explore", "#instagramreels", "#youtubeshorts"]


def _clean(t: str) -> str:
    t = re.sub(r"\s+", " ", t or "").strip()
    return t


def keywords(words: list[dict], start: float = 0, end: float | None = None, limit: int = 8) -> list[str]:
    toks = []
    for w in words or []:
        s = float(w.get("start", 0))
        if s < start or (end is not None and s > end):
            continue
        raw = re.sub(r"[^a-zA-Z0-9\u0900-\u097F']", "", str(w.get("text", ""))).lower()
        if len(raw) >= 3 and raw not in STOP and not raw.isdigit():
            toks.append(raw)
    counts = Counter(toks)
    top = [w.capitalize() for w, _ in counts.most_common(limit)]
    # Keep longest/most distinctive first but preserve frequency order
    return top


def generate(words: list[dict], moment: dict | None = None, title: str = "",
             start: float = 0, end: float | None = None,
             extra_hashtags: list[str] | None = None) -> dict:
    mo = moment or {}
    tag = str(mo.get("tag") or "peak").lower()
    score = mo.get("score")
    kw = keywords(words, start, end, limit=8)

    # Spoken lines in this window for hook / description
    spoken = " ".join(str(w.get("text", "")) for w in (words or [])
                      if start <= float(w.get("start", 0)) <= (end if end is not None else 1e9))
    spoken = _clean(spoken)
    snippet = spoken[:110].rstrip()
    if snippet and len(spoken) > 110:
        snippet = snippet.rsplit(" ", 1)[0] + "..."

    lead = kw[0] if kw else (title.split()[0].strip("|-–") if title else "Is video")
    lead = lead[:28]
    tag_line, base_tags = TAG_META.get(tag, TAG_META["peak"])

    hook = (snippet[:80].rstrip(".,!? ") + " 😱") if len(snippet) >= 22 else f"{lead} — wait for it 👀"
    title_line = f"{lead}: {tag_line.split(' ', 1)[-1]}" if lead else tag_line
    if score is not None:
        title_line = f"{title_line} (Viral score {score})"

    desc_lines = [
        tag_line + ".",
        (f"“{snippet}”" if snippet else "Pura moment dekho end tak — twist hair."),
        "Agar ye reel pasand aayi to like + follow karo aur apna favourite moment comment mein bhejo 👇",
    ]
    description = "\n".join(desc_lines)

    tag_words = [re.sub(r"[^a-zA-Z0-9]", "", k).lower() for k in kw[:4]]
    hashtags = list(dict.fromkeys(base_tags + ["#" + t for t in tag_words if len(t) >= 4] + GENERIC))[:11]

    if extra_hashtags:
        extras = [h if h.startswith("#") else "#" + re.sub(r"[^a-zA-Z0-9\u0900-\u097F]", "", h).lower()
                  for h in extra_hashtags if str(h).strip()]
        hashtags = list(dict.fromkeys(hashtags + [e for e in extras if len(e) > 1]))[:14]

    caption = f"{hook}\n\n{description}\n\n{' '.join(hashtags)}"
    focus_word = kw[0] if kw else "Ye"
    angles = [
        {"angle": "Hook-first", "hook": hook, "title": title_line,
         "why": "Pehle 3 sec mein direct punch — fast scroll-stop ke liye best."},
        {"angle": "Curiosity / Insight", "hook": f"Kya aapne kabhi {focus_word} ka ye side dekha hai? 👀",
         "title": f"{focus_word} ka hidden twist — end tak dekho",
         "why": "Question + payoff structure, podcast aur tutorial clips ke liye strong."},
        {"angle": "Bold / Hype", "hook": f"{focus_word.upper()} 😱 YE MOMENT VIRAL HAI!",
         "title": f"{focus_word.upper()} 🔥 Full energy cut",
         "why": "High-energy wording, Reels/TikTok ke fast-paced feed ke liye."},
    ]
    return {
        "hook": hook,
        "title": title_line,
        "description": description,
        "hashtags": hashtags,
        "caption": caption,
        "angles": angles,
        "keywords": kw,
        "tag": tag,
        "score": score,
        "tip": "Best posting window: 7–9 PM ya 12–2 PM (audience active peak). Pehle 3 sec mein hook rakho.",
        "disclaimer": "Viral score audio-energy + motion + speech ka heuristic hai; koi bhi tool 100% viral guarantee nahi de sakta.",
    }
