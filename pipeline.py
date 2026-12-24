"""Real video analysis, smart reframing and ASS-caption rendering with ffmpeg."""
from __future__ import annotations

import json
import math
import os
import subprocess
import wave
from pathlib import Path

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"


def run(cmd, *, capture=True, check=True, stdin=None):
    return subprocess.run(
        cmd,
        input=stdin,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        check=check,
    )


def probe(path: Path) -> dict:
    p = run([FFPROBE, "-v", "error", "-show_entries",
             "format=duration,size:stream=codec_type,width,height,r_frame_rate",
             "-of", "json", str(path)])
    data = json.loads(p.stdout or b"{}")
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {
        "duration": float(fmt.get("duration") or v.get("duration") or 0),
        "size": int(fmt.get("size") or 0),
        "width": int(v.get("width") or 0),
        "height": int(v.get("height") or 0),
        "fps": v.get("r_frame_rate", "30/1"),
        "has_audio": a is not None,
    }


def audio_energy(path: Path, step: float = 0.25) -> list[float]:
    """Decode audio to 16kHz mono PCM and compute RMS per `step` seconds."""
    p = run([FFMPEG, "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
             "-f", "s16le", "pipe:1"], check=False)
    raw = p.stdout or b""
    samples = int(16000 * step)
    out = []
    for i in range(0, len(raw) - samples * 2 + 1, samples * 2):
        chunk = raw[i:i + samples * 2]
        # Fast RMS from 16-bit signed little endian
        import array
        arr = array.array("h")
        arr.frombytes(chunk)
        if not arr:
            out.append(0.0)
            continue
        s = sum(v * v for v in arr[::4])  # sample every 4th value for speed
        n = len(arr[::4])
        out.append(math.sqrt(s / max(1, n)) / 32768.0)
    return out


def visual_motion(path: Path, fps: float = 2.0) -> list[float]:
    """Sample grayscale frames and compute frame-to-frame motion per interval."""
    p = run([FFMPEG, "-v", "error", "-i", str(path), "-vf", f"fps={fps},scale=96:54,format=gray",
             "-f", "rawvideo", "pipe:1"], check=False)
    raw = p.stdout or b""
    size = 96 * 54
    frames = [raw[i:i + size] for i in range(0, len(raw) - size + 1, size)]
    out = [0.0]
    for prev, cur in zip(frames, frames[1:]):
        diff = sum(abs(a - b) for a, b in zip(prev[::6], cur[::6]))
        out.append(diff / max(1, len(prev[::6])) / 255.0)
    return out


def subject_x(path: Path, start: float, end: float, target_w: int, target_h: int) -> float:
    """Estimate horizontal subject position via skin-tone + brightness centroid."""
    p = run([FFMPEG, "-v", "error", "-ss", f"{max(0, start):.2f}", "-t", f"{max(1, end - start):.2f}",
             "-i", str(path), "-vf", "fps=1,scale=96:54,format=rgb24",
             "-f", "rawvideo", "pipe:1"], check=False)
    raw = p.stdout or b""
    frame_size = 96 * 54 * 3
    xs = []
    for i in range(0, len(raw) - frame_size + 1, frame_size):
        f = raw[i:i + frame_size]
        total_w, sum_x = 0.0, 0.0
        for idx in range(0, frame_size, 3 * 4):  # sample every 4th pixel
            r, g, b = f[idx], f[idx + 1], f[idx + 2]
            x = (idx // 3) % 96
            skin = (r > 70 and g > 35 and b > 20 and r > g + 12 and r > b + 18 and r > g > b)
            weight = (1.6 if skin else 0.15) * (0.4 + (r + g + b) / 765.0)
            total_w += weight
            sum_x += weight * x
        if total_w > 0:
            xs.append(sum_x / total_w / 96.0)
    if not xs:
        return 0.5
    xs.sort()
    return xs[len(xs) // 2]  # median subject position 0..1


def analyze(source: Path, clip_len: float = 25.0, max_clips: int = 6,
            section_from: float = 0.0, section_to: float | None = None) -> dict:
    """Find real high-energy / high-motion moments and generate real thumbnails."""
    meta = probe(source)
    dur = meta["duration"]
    if dur <= 0:
        raise RuntimeError("Video duration could not be read")
    lo = max(0.0, min(dur - 0.5, float(section_from or 0)))
    hi = min(dur, float(section_to)) if section_to and float(section_to) > lo else dur
    e_step, v_step = 0.25, 0.5
    energy = audio_energy(source, e_step)
    motion = visual_motion(source, 1.0 / v_step)
    if not energy:
        energy = [0.0] * max(1, int(dur / e_step))
    if not motion:
        motion = [0.0] * max(1, int(dur / v_step))
    # Normalize over the requested window so section scans stay sensitive
    e_lo, e_hi = int(lo / e_step), max(int(lo / e_step) + 1, min(len(energy), int(hi / e_step) + 1))
    m_lo, m_hi = int(lo / v_step), max(int(lo / v_step) + 1, min(len(motion), int(hi / v_step) + 1))

    def at(arr, step, t):
        i = max(0, min(len(arr) - 1, int(t / step)))
        return arr[i]

    # Normalize signals robustly
    def norm(arr):
        s = sorted(arr)
        hi = s[int(len(s) * 0.92)] if s else 0
        return [min(1.0, v / max(hi, 1e-6)) for v in arr]

    ne, nm = norm(energy[e_lo:e_hi]), norm(motion[m_lo:m_hi])
    smooth = [sum(ne[max(0, i - 2):i + 3]) / len(ne[max(0, i - 2):i + 3]) for i in range(len(ne))]

    def at_local(arr, step, t):
        i = max(0, min(len(arr) - 1, int((t - lo) / step)))
        return arr[i]

    length = min(clip_len, hi - lo)
    stride = max(2.0, length / 4)
    candidates = []
    t = lo
    while t + length <= hi + 0.1:
        end = min(hi, t + length)
        e_vals = [at_local(smooth, e_step, x) for x in [t + i * 0.5 for i in range(int(length / 0.5))]]
        m_vals = [at_local(nm, v_step, x) for x in [t + i * 0.5 for i in range(int(length / 0.5))]]
        mean_e = sum(e_vals) / max(1, len(e_vals))
        peak_e = max(e_vals) if e_vals else 0
        mean_m = sum(m_vals) / max(1, len(m_vals))
        # A moment is engaging when it has strong speech/energy with a peak and motion
        raw_score = mean_e * 0.45 + peak_e * 0.35 + mean_m * 0.20
        if meta["has_audio"] is False:
            raw_score = mean_m
        candidates.append({"start": round(t, 2), "end": round(end, 2),
                           "raw": raw_score, "peak": peak_e, "motion": mean_m})
        t += stride

    if not candidates:
        candidates = [{"start": 0.0, "end": round(dur, 2), "raw": 0.5, "peak": 0.5, "motion": 0.5}]

    # Pick non-overlapping-ish top moments, sort by start time for timeline display
    picked = []
    for c in sorted(candidates, key=lambda x: -x["raw"]):
        if any(abs(c["start"] - p["start"]) < length * 0.65 for p in picked):
            continue
        picked.append(c)
        if len(picked) >= max_clips:
            break
    picked.sort(key=lambda x: x["start"])

    top = max(p["raw"] for p in picked) or 1.0
    moments = []
    for i, c in enumerate(picked, 1):
        score = int(max(35, min(99, round(35 + 64 * (c["raw"] / top)))))
        if c["motion"] > 0.55 and c["peak"] > 0.6:
            tag = "Hype"
        elif c["motion"] > 0.45:
            tag = "Action"
        elif c["peak"] > 0.7:
            tag = "Peak"
        else:
            tag = "Insight"
        thumb = f"thumb_{i}.jpg"
        ts = max(0.0, c["start"] + min(3.0, (c["end"] - c["start"]) * 0.2))
        run([FFMPEG, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(source),
             "-frames:v", "1", "-vf", "scale=270:-2", "-q:v", "4", str(source.parent / thumb)], check=False)
        crop_x = subject_x(source, c["start"], c["end"], meta["width"], meta["height"])
        moments.append({
            "id": f"m{i}", "index": i, "start": c["start"], "end": c["end"],
            "score": score, "tag": tag, "thumb": thumb,
            "energy": round(c["raw"], 3), "focus": round(crop_x, 3),
        })
    return {"meta": meta, "moments": moments, "clip_len": length}


# ---------------------------- Captions / ASS ----------------------------
STYLES = {
    "karaoke":    {"font": "Droid Sans",      "size": 46, "color": "&H00FFFFFF", "hl": "&H0014D6FF", "outline": 3, "mode": "karaoke",  "words": 4, "bold": 1},
    "hype":       {"font": "MiSans Latin",    "size": 52, "color": "&H00FFFFFF", "hl": "&H0015D6FF", "outline": 4, "mode": "pill",     "words": 3, "bold": -1},
    "thunder":    {"font": "Droid Sans",      "size": 56, "color": "&H00FFFFFF", "hl": "&H0000FF66", "outline": 5, "mode": "highlight","words": 3, "bold": -1},
    "candy":      {"font": "Coming Soon",     "size": 44, "color": "&H00FFFFFF", "hl": "&H00B347FF", "outline": 3, "mode": "highlight","words": 3, "bold": 0},
    "minimal":    {"font": "Droid Sans",      "size": 36, "color": "&H00D9D9D9", "hl": "&H00FFFFFF", "outline": 1, "mode": "highlight","words": 4, "bold": 0},
    "neon":       {"font": "Droid Sans",      "size": 46, "color": "&H00FFFFFF", "hl": "&H00FF66FF", "outline": 3, "mode": "highlight","words": 3, "bold": -1, "glow": 8},
    "cinematic":  {"font": "MiSans Latin",    "size": 38, "color": "&H00F2F2F2", "hl": "&H0015D6FF", "outline": 2, "mode": "karaoke",  "words": 4, "bold": 0, "band": True},
    "lesson":     {"font": "Droid Sans",      "size": 42, "color": "&H00FFFFFF", "hl": "&H0015D6FF", "outline": 3, "mode": "karaoke",  "words": 4, "bold": 0},
    "punch":      {"font": "Droid Sans",      "size": 64, "color": "&H00FFFFFF", "hl": "&H00473BFF", "outline": 5, "mode": "oneword",  "words": 1, "bold": -1},
    "darkcard":   {"font": "Droid Sans",      "size": 40, "color": "&H00FFFFFF", "hl": "&H00FFFFFF", "outline": 2, "mode": "pill",     "words": 3, "bold": 0, "band": True},
    "typewriter": {"font": "Cutive Mono",     "size": 36, "color": "&H00FFFFFF", "hl": "&H0000FF66", "outline": 1, "mode": "highlight","words": 3, "bold": 0, "band": True},
    "bounce":     {"font": "Coming Soon",     "size": 50, "color": "&H00FFFFFF", "hl": "&H00B347FF", "outline": 4, "mode": "pill",     "words": 3, "bold": -1},
    "hormozi":    {"font": "MiSans Latin",    "size": 56, "color": "&H00FFFFFF", "hl": "&H0016D700", "outline": 5, "mode": "highlight","words": 3, "bold": -1},
    "mrbeast":    {"font": "MiSans Latin",    "size": 62, "color": "&H00FFFFFF", "hl": "&H0014D6FF", "outline": 6, "mode": "oneword",  "words": 1, "bold": -1},
}


def ass_time(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def esc_ass(s: str) -> str:
    return s.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


def hex_to_ass(color: str, default: str) -> str:
    """Accept #RRGGBB and return &H00BBGGRR."""
    if not color or not color.startswith("#") or len(color) != 7:
        return default
    r, g, b = color[1:3], color[3:5], color[5:7]
    return "&H00" + b + g + r


def build_ass(words: list[dict], start: float, end: float, style_name: str,
              width: int, height: int, hl_color: str = "", position: float = 0.78,
              hook: str = "") -> str:
    st = STYLES.get(style_name, STYLES["karaoke"])
    hl = hex_to_ass(hl_color, st["hl"])
    play_res_y = 960 if height > width else (720 if width == height else 540)
    play_res_x = int(play_res_y * width / height)
    font_size = int(st["size"] * play_res_y / 960)
    margin_v = int((1.0 - position) * play_res_y)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_res_x}
PlayResY: {play_res_y}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Base,{st['font']},{font_size},{st['color']},{hl},&H00000000,&H64000000,{st['bold']},0,0,0,100,100,0,0,1,{st['outline']},1,2,28,28,{margin_v},1
Style: Box,{st['font']},{font_size},{st['color']},{hl},&H00000000,&H40000000,{st['bold']},0,0,0,100,100,0,0,3,{max(4, st['outline'])},0,2,36,36,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    # Hook text at top for first 3 seconds
    if hook:
        hook_end = min(end - start, 3.2)
        events.append(f"Dialogue: 5,{ass_time(0)},{ass_time(hook_end)},Base,,0,0,{int(play_res_y * 0.84)},,{{\\an8\\fs{int(font_size * 0.62)}\\b1\\bord2\\fad(150,250)}}{esc_ass(hook)}")

    rel = [{"text": w["text"], "start": max(0.0, w["start"] - start), "end": min(end - start, w["end"] - start)}
           for w in words if w["end"] > start and w["start"] < end]
    rel = [w for w in rel if w["end"] > w["start"]]
    if not rel:
        return header + "\n".join(events)

    group_n = st["words"]
    for gi in range(0, len(rel), group_n):
        grp = rel[gi:gi + group_n]
        g0, g1 = grp[0]["start"], grp[-1]["end"]
        if g1 <= g0:
            continue
        if st["mode"] == "karaoke":
            tags = []
            for w in grp:
                cs = max(1, int(round((w["end"] - w["start"]) * 100)))
                tags.append(f"{{\\kf{cs}}}{esc_ass(w['text'])}")
            line = " ".join(tags)
            events.append(f"Dialogue: 2,{ass_time(g0)},{ass_time(g1 + 0.15)},Base,,0,0,,{{\\fad(60,60)}}{line}")
        elif st["mode"] == "oneword":
            for w in grp:
                events.append(f"Dialogue: 3,{ass_time(w['start'])},{ass_time(w['end'] + 0.1)},Box,,0,0,,{{\\fscx115\\fscy115\\t(0,90,\\fscx100\\fscy100)}}{esc_ass(w['text'].upper())}")
        else:
            # Highlight active word; optionally opaque box around whole phrase
            box_style = "Box" if st.get("band") else "Base"
            for wi, w in enumerate(grp):
                parts = []
                for j, other in enumerate(grp):
                    txt = esc_ass(other["text"].upper() if st["bold"] == -1 else other["text"])
                    if st["mode"] == "pill" and j == wi:
                        parts.append(f"{{\\c{hl}\\bord{max(5, st['outline'])}\\3c&H00000000&}}{txt}{{\\c{st['color']}\\bord{st['outline']}}}")
                    elif j == wi:
                        parts.append(f"{{\\c{hl}\\fscx112\\fscy112\\t(0,80,\\fscx100\\fscy100)}}{txt}")
                    else:
                        parts.append(f"{{\\c{st['color']}}}{txt}")
                ev_start = g0 if wi == 0 else grp[wi - 1]["end"]
                ev_end = grp[wi + 1]["start"] if wi + 1 < len(grp) else g1 + 0.15
                if ev_end <= ev_start:
                    ev_start, ev_end = w["start"], w["end"] + 0.1
                events.append(f"Dialogue: 3,{ass_time(ev_start)},{ass_time(ev_end)},{box_style},,0,0,,{' '.join(parts)}")
    if st.get("glow"):
        # Simple glow approximation via shadow blur is handled by outline/shadow in libass
        pass
    return header + "\n".join(events) + "\n"


# ---------------------------- Render ----------------------------
def render_clip(source: Path, out: Path, *, start: float, end: float,
                ratio: str = "9-16", style: str = "karaoke", words: list[dict] | None = None,
                focus: float = 0.5, hl_color: str = "", position: float = 0.78,
                speed: float = 1.0, bg: str = "blur", music: Path | None = None,
                music_volume: float = 0.22, hook: str = "", logo: Path | None = None,
                bg_color: str = "", bg_image: Path | None = None,
                reaction: Path | None = None, voiceover: Path | None = None,
                progress_cb=None) -> Path:
    """Render a real MP4 clip: smart crop, split-screen, captions, music, voiceover."""
    meta = probe(source)
    W, H = meta["width"], meta["height"]
    out_w, out_h = {"9-16": (540, 960), "1-1": (720, 720), "16-9": (960, 540)}.get(ratio, (540, 960))

    def report(p):
        if progress_cb:
            progress_cb(p)

    report(0.05)
    dur = max(0.5, end - start)
    cmd = [FFMPEG, "-y", "-v", "error", "-ss", f"{max(0, start):.3f}", "-t", f"{dur:.3f}", "-i", str(source)]
    next_idx = 1

    def add_input(path: Path | None, loop: bool = False, stream: bool = False):
        nonlocal next_idx, cmd
        if not path or not path.exists():
            return None
        idx = next_idx
        next_idx += 1
        if loop:
            cmd += ["-loop", "1"]
        if stream:
            cmd += ["-stream_loop", "-1"]
        cmd += ["-i", str(path)]
        return idx

    logo_idx = add_input(logo, loop=True)
    music_idx = add_input(music, stream=True)
    bgimg_idx = add_input(bg_image, loop=True)
    reaction_idx = add_input(reaction, stream=True)
    voice_idx = add_input(voiceover)

    filters = []
    audio_only = W <= 0 or H <= 0
    split = reaction_idx is not None and ratio == "9-16"
    cap_pos = 0.54 if split else position

    if audio_only:
        # Audio file → real animated waveform video canvas
        canvas_col = (bg_color or "#151226").lstrip("#")
        wf = f"[0:a]showwaves=s={out_w}x240:mode=cline:colors=0x8B5CF6|0xFF5C8A:rate=30[wave]"
        filters.append(wf)
        filters.append(f"color=c=0x{canvas_col}:s={out_w}x{out_h}:r=30[bg]")
        filters.append("[bg][wave]overlay=0:(H-h)/2[base]")
    else:
        if split:
            # reaction layout uses stacked frames, no backdrop needed
            bg_filter = None
        elif bgimg_idx is not None:
            bg_filter = (f"[{bgimg_idx}:v]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
                         f"crop={out_w}:{out_h}[bg]")
        elif bg == "solid":
            col = (bg_color or "#111114").lstrip("#")
            bg_filter = f"color=c=0x{col}:s={out_w}x{out_h}:r=30[bg]"
        else:
            sigma = 18 if bg == "video" else 22
            bg_filter = (f"[0:v]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
                         f"crop={out_w}:{out_h},gblur=sigma={sigma},eq=brightness=-0.10[bg]")
        if bg_filter:
            filters.append(bg_filter)

        # Compute crop for the foreground subject
        top_h = int(out_h * 0.6) // 2 * 2 if split else out_h
        target_ratio = out_w / top_h
        if target_ratio > W / H:
            crop_w, crop_h = W, int(W / target_ratio)
            crop_h = min(H, max(2, crop_h - crop_h % 2))
            crop_w = min(W, int(crop_h * target_ratio))
            crop_w -= crop_w % 2
        else:
            crop_h, crop_w = H, int(H * target_ratio)
            crop_w = min(W, max(2, crop_w - crop_w % 2))
            crop_h = min(H, int(crop_w / target_ratio))
            crop_h -= crop_h % 2
        max_x, max_y = max(0, W - crop_w), max(0, H - crop_h)
        cx = int(max_x * min(1.0, max(0.0, focus)))
        cy = max_y // 2

        if ratio == "16-9" and W / H >= 1.5:
            fg = (f"[0:v]scale={out_w}:{top_h}:force_original_aspect_ratio=decrease,"
                  f"pad={out_w}:{top_h}:(ow-iw)/2:(oh-ih)/2:color=0x000000[fg]")
        else:
            fg = f"[0:v]crop={crop_w}:{crop_h}:{cx}:{cy},scale={out_w}:{top_h}[fg]"
        filters.append(fg)

        if split:
            bot_h = out_h - top_h
            filters.append(f"[{reaction_idx}:v]fps=30,scale={out_w}:{bot_h}:force_original_aspect_ratio=increase,"
                           f"crop={out_w}:{bot_h}[rx]")
            filters.append(f"[fg][rx]vstack=inputs=2[base]")
        else:
            filters.append("[bg][fg]overlay=(W-w)/2:(H-h)/2[base]")

    last = "base"
    if speed != 1.0:
        filters.append(f"[{last}]setpts=PTS/{speed},fps=30[spd]")
        last = "spd"

    ass_path = out.parent / f"{out.stem}.ass"
    if words:
        ass_path.write_text(build_ass(words, start, end, style, out_w, out_h, hl_color, cap_pos, hook), encoding="utf-8")
        escaped = str(ass_path).replace("\\", "/").replace(":", "\\:")
        filters.append(f"[{last}]ass='{escaped}'[cap]")
        last = "cap"

    if logo_idx is not None:
        filters.append(f"[{logo_idx}:v]scale=120:-1[lgscale]")
        filters.append(f"[{last}][lgscale]overlay=W-w-20:20:alpha=0.85[lg]")
        last = "lg"

    mix = []
    main_gain = "0.25" if voice_idx is not None else "0.85"
    if meta["has_audio"]:
        a_chain = f"atempo={min(2.0, max(0.5, speed))}," if speed != 1.0 else ""
        mix.append(f"[0:a]{a_chain}volume={main_gain}[a0]")
    if music_idx is not None:
        mg = music_volume * (0.5 if voice_idx is not None else 1.0)
        mix.append(f"[{music_idx}:a]volume={mg:.3f}[m]")
    if voice_idx is not None:
        mix.append(f"[{voice_idx}:a]volume=1.15[v]")
    if len(mix) >= 2:
        ins = "".join(f"[{t}]" for t in ("a0" if meta["has_audio"] else None,
                                        "m" if music_idx is not None else None,
                                        "v" if voice_idx is not None else None) if t)
        mix.append(f"{ins}amix=inputs={ins.count('[')}:duration=first:normalize=0[aout]")
    elif mix:
        mix.append(mix.pop().replace("[a0]", "[aout]").replace("[m]", "[aout]").replace("[v]", "[aout]"))

    full_filter = ";".join(filters + mix)
    cmd += ["-filter_complex", full_filter, "-map", f"[{last}]"]
    if mix:
        cmd += ["-map", "[aout]"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(out)]

    report(0.15)
    p = subprocess.run(cmd, capture_output=True)
    report(0.95)
    if p.returncode != 0:
        raise RuntimeError((p.stderr.decode("utf-8", "replace") or "ffmpeg render failed")[-1200:])
    return out


# ---------------------------- Compilation / Supercuts ----------------------------
XFADE = {"fade": "fade", "whip": "slideleft", "punch": "smoothleft", "glitch": "fadewhite", "none": ""}


def compile_clips(clips: list[Path], out: Path, transition: str = "fade",
                  target: tuple[int, int] = (540, 960)) -> Path:
    """Stitch rendered clips into one highlight reel with real scene transitions."""
    if not clips:
        raise RuntimeError("Koi clip select nahi kiya")
    if len(clips) == 1:
        run([FFMPEG, "-y", "-v", "error", "-i", str(clips[0]), "-c", "copy", str(out)], check=True)
        return out
    cmd = [FFMPEG, "-y", "-v", "error"]
    for c in clips:
        cmd += ["-i", str(c)]
    W, H = target
    td = 0.4
    xf = XFADE.get(transition, "fade")
    filters = []
    for i, c in enumerate(clips):
        filters.append(f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                       f"fps=30,setsar=1,format=yuv420p[v{i}]")
        filters.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
    cur_v, cur_a, offset = "v0", "a0", 0.0
    # Use ffprobe durations for xfade offsets
    durs = [probe(c)["duration"] for c in clips]
    for i in range(1, len(clips)):
        offset = max(0.1, sum(durs[:i]) - td * i)
        nv, na = f"vx{i}", f"ax{i}"
        filters.append(f"[{cur_v}][v{i}]xfade=transition={xf}:duration={td}:offset={offset:.3f}[{nv}]")
        filters.append(f"[{cur_a}][a{i}]acrossfade=d={td}[{na}]")
        cur_v, cur_a = nv, na
    cmd += ["-filter_complex", ";".join(filters), "-map", f"[{cur_v}]", "-map", f"[{cur_a}]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError((p.stderr.decode("utf-8", "replace") or "Compilation failed")[-1200:])
    return out


def thumbnail(source: Path, t: float, out: Path) -> Path:
    run([FFMPEG, "-y", "-v", "error", "-ss", f"{max(0, t):.2f}", "-i", str(source),
         "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "3", str(out)], check=False)
    return out


# ---------------------------- Subtitle exports ----------------------------
def export_subtitles(words: list[dict], fmt: str = "srt", start: float = 0.0,
                     end: float | None = None) -> str:
    """Export timed words as .srt, .vtt or plain .txt transcript."""
    rel = [w for w in (words or [])
           if w["end"] > start and (end is None or w["start"] < end)]
    rel = [{"text": w["text"], "start": max(0.0, w["start"] - start),
            "end": min(end - start if end is not None else 1e9, w["end"] - start)} for w in rel]
    if fmt == "txt":
        return " ".join(w["text"] for w in rel) + "\n"

    def stamp(t, sep):
        t = max(0.0, t)
        h, m, s = int(t // 3600), int((t % 3600) // 60), t % 60
        return f"{h:02d}:{m:02d}:{int(s):02d}{sep}{int((s % 1) * 1000):03d}"

    group, lines = [], []
    def flush(grp):
        if not grp:
            return
        idx = len(lines) + 1
        txt = " ".join(w["text"] for w in grp)
        if fmt == "srt":
            lines.append(f"{idx}\n{stamp(grp[0]['start'], ',')} --> {stamp(grp[-1]['end'], ',')}\n{txt}\n")
        else:
            lines.append(f"{stamp(grp[0]['start'], '.')} --> {stamp(grp[-1]['end'], '.')}\n{txt}\n")
    for w in rel:
        if group and w["start"] - group[-1]["end"] > 0.8:
            flush(group); group = []
        group.append(w)
        if len(group) >= 8:
            flush(group); group = []
    flush(group)
    head = "WEBVTT\n\n" if fmt == "vtt" else ""
    return head + "\n".join(lines)


# ---------------------------- Subtitle parsing ----------------------------
import re


def parse_timestamp(s: str) -> float:
    s = s.strip().replace(",", ".")
    parts = s.split(":")
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    if len(parts) == 2:
        return int(parts[0]) * 60 + float(parts[1])
    return float(parts[0])


def parse_subtitles(text: str) -> list[dict]:
    """Parse SRT or WebVTT into timed words (evenly distributed within each cue)."""
    text = text.replace("\ufeff", "").strip()
    blocks = re.split(r"\n\s*\n", text)
    words = []
    for block in blocks:
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if not lines:
            continue
        ti = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if ti is None:
            continue
        start_s, end_s = lines[ti].split("-->", 1)
        start = parse_timestamp(start_s.split()[0])
        end = parse_timestamp(end_s.split()[0])
        cue = " ".join(l for l in lines[ti + 1:] if not l.isdigit())
        cue = re.sub(r"<[^>]+>", "", cue).strip()
        toks = cue.split()
        if not toks or end <= start:
            continue
        step = (end - start) / len(toks)
        for i, tok in enumerate(toks):
            words.append({"text": tok, "start": round(start + i * step, 3), "end": round(start + (i + 1) * step, 3)})
    return words
