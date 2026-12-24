"""Procedural royalty-free background tracks (pure Python, no external deps)."""
from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

SR = 22050
DURATION = 20.0

TRACKS = {
    "midnight_hype": {"name": "Midnight Hype", "mood": "Hype", "category": "Electronic", "bpm": 128, "root": 110.0, "chords": [0, 3, 5, 7], "wave": "saw", "hat": 0.16},
    "desi_bounce":   {"name": "Desi Bounce", "mood": "Desi / Fun", "category": "Electronic", "bpm": 112, "root": 146.83, "chords": [0, 2, 5, 7], "wave": "tri", "hat": 0.12},
    "podcast_intro": {"name": "Podcast Intro", "mood": "Clean / Talk", "category": "Ambient", "bpm": 96, "root": 130.81, "chords": [0, 5, 7, 3], "wave": "sine", "hat": 0.05},
    "cinematic":     {"name": "Cinematic Rise", "mood": "Storytelling", "category": "Cinematic", "bpm": 84, "root": 98.0, "chords": [0, 3, 7, 10], "wave": "tri", "hat": 0.03},
    "lofi_chill":    {"name": "Lo-fi Chill", "mood": "Chill", "category": "Ambient", "bpm": 88, "root": 123.47, "chords": [0, 3, 7, 10], "wave": "sine", "hat": 0.09},
    "arcade_level":  {"name": "Arcade Level Up", "mood": "Gaming", "category": "Synth", "bpm": 140, "root": 164.81, "chords": [0, 4, 7, 12], "wave": "square", "hat": 0.18},
    "synth_drive":   {"name": "Synth Drive", "mood": "Retro / Neon", "category": "Synth", "bpm": 122, "root": 110.0, "chords": [0, 3, 7, 5], "wave": "saw", "hat": 0.10},
    "docu_pulse":    {"name": "Documentary Pulse", "mood": "Narration", "category": "Documentary", "bpm": 100, "root": 116.54, "chords": [0, 5, 3, 7], "wave": "tri", "hat": 0.04},
    "strings_soul":  {"name": "Strings Soul", "mood": "Emotional", "category": "Strings", "bpm": 76, "root": 130.81, "chords": [0, 7, 5, 3], "wave": "tri", "hat": 0.01},
    "ambient_cloud": {"name": "Ambient Cloud", "mood": "Calm / Focus", "category": "Ambient", "bpm": 68, "root": 98.0, "chords": [0, 5, 10, 7], "wave": "sine", "hat": 0.0},
    "electro_spark": {"name": "Electro Spark", "mood": "Energy", "category": "Electronic", "bpm": 132, "root": 123.47, "chords": [0, 5, 7, 3], "wave": "square", "hat": 0.15},
    "piano_moment":  {"name": "Piano Moment", "mood": "Story / Reflection", "category": "Piano", "bpm": 80, "root": 174.61, "chords": [0, 7, 5, 3], "wave": "sine", "hat": 0.0},
    "orch_epic":     {"name": "Orchestral Epic", "mood": "Grand / Trailer", "category": "Orchestral", "bpm": 90, "root": 87.31, "chords": [0, 3, 7, 10], "wave": "tri", "hat": 0.02},
    "hormozi_hit":   {"name": "Hormozi Hit", "mood": "Punchy / Business", "category": "Cinematic", "bpm": 118, "root": 98.0, "chords": [0, 0, 5, 7], "wave": "saw", "hat": 0.12},
}


def ensure_tracks(folder: Path) -> list[dict]:
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for key, cfg in TRACKS.items():
        p = folder / f"{key}.wav"
        if not p.exists():
            _generate(p, cfg)
        out.append({"id": key, "name": cfg["name"], "mood": cfg["mood"],
                    "category": cfg.get("category", "Cinematic"), "bpm": cfg["bpm"],
                    "url": f"/api/music/{key}.wav"})
    return out


def _generate(path: Path, cfg: dict):
    rng = random.Random(hash(cfg["name"]) & 0xFFFF)
    n = int(SR * DURATION)
    beat = 60.0 / cfg["bpm"]
    samples = []
    chord_len = beat * 4
    for i in range(n):
        t = i / SR
        bt = t % beat / beat
        chord_idx = int(t // chord_len) % len(cfg["chords"])
        semis = cfg["chords"][chord_idx]
        freq = cfg["root"] * (2 ** (semis / 12))
        # Bass
        phase = 2 * math.pi * (freq / 2) * t
        bass = math.sin(phase) * 0.28 * math.exp(-2.4 * bt)
        # Arpeggio / lead
        arp_f = freq * (1 if int(t / (beat / 2)) % 2 == 0 else 1.5)
        ap = 2 * math.pi * arp_f * t
        if cfg["wave"] == "saw":
            lead = (2 * (ap / math.pi % 1) - 1) * 0.11
        elif cfg["wave"] == "square":
            lead = (1 if math.sin(ap) > 0 else -1) * 0.09
        elif cfg["wave"] == "tri":
            lead = (2 * abs(2 * (ap / (2 * math.pi) % 1) - 1) - 1) * 0.14
        else:
            lead = math.sin(ap) * 0.15
        lead *= math.exp(-3.0 * (t % (beat / 2)) / (beat / 2))
        # Kick
        kick = 0.0
        if bt < 0.18:
            kf = 120 * math.exp(-28 * bt) + 45
            kick = math.sin(2 * math.pi * kf * (bt * beat)) * 0.36 * math.exp(-18 * bt)
        # Hat
        hat = (rng.random() * 2 - 1) * cfg["hat"] * math.exp(-45 * (t % (beat / 2)) / (beat / 2))
        # Pad
        pad = math.sin(2 * math.pi * freq * t) * 0.06 + math.sin(2 * math.pi * freq * 1.5 * t) * 0.04
        val = max(-0.95, min(0.95, bass + lead + kick + hat + pad))
        samples.append(int(val * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(struct.pack("<" + "h" * len(samples), *samples))
