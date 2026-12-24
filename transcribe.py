"""On-device Whisper (sherpa-onnx) speech-to-text with timed words.

Recognition runs in a short-lived child process so the web server keeps a small
memory footprint (important on 512 MB free-tier hosts).
"""
from __future__ import annotations

import array
import ctypes
import glob
import json
import os
import re
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODEL_DIR = Path(os.environ.get("CLIPZY_WHISPER_DIR", str(ROOT / "models" / "whisper-tiny")))
_RECOGNIZER = None
_AVAILABLE = None


def _model_files() -> tuple[Path, Path, Path]:
    return (
        MODEL_DIR / "tiny-encoder.int8.onnx",
        MODEL_DIR / "tiny-decoder.int8.onnx",
        MODEL_DIR / "tiny-tokens.txt",
    )


def _recognizer(language: str = ""):
    global _RECOGNIZER, _AVAILABLE
    if _RECOGNIZER is not None or _AVAILABLE is False:
        return _RECOGNIZER
    try:
        # Preload ONNX runtime shared lib before sherpa_onnx loads its extension.
        base = Path(sysconfig.get_paths()["purelib"]) / "sherpa_onnx" / "lib"
        for lib in glob.glob(str(base / "libonnxruntime.so*")):
            ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
        import sherpa_onnx
        enc, dec, tok = _model_files()
        if not (enc.exists() and dec.exists() and tok.exists()):
            _AVAILABLE = False
            return None
        lang = language or os.environ.get("CLIPZY_WHISPER_LANG") or ""
        threads = int(os.environ.get("CLIPZY_WHISPER_THREADS", "2"))
        _RECOGNIZER = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(enc), decoder=str(dec), tokens=str(tok),
            language=lang, task="transcribe",
            num_threads=threads, enable_segment_timestamps=True,
        )
        return _RECOGNIZER
    except Exception as e:
        print("[transcribe] unavailable:", e, flush=True)
        _AVAILABLE = False
        return None


def available() -> bool:
    """Cheap check: does not load the ~475 MB model into the server process."""
    if _AVAILABLE is False:
        return False
    import importlib.util
    if importlib.util.find_spec("sherpa_onnx") is None:
        return False
    return all(p.exists() for p in _model_files())


def _pcm16(source: Path, max_seconds: float) -> tuple[int, list[float]]:
    p = subprocess.run(
        ["ffmpeg", "-v", "error", "-t", str(max_seconds), "-i", str(source),
         "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"],
        capture_output=True, check=False,
    )
    arr = array.array("h")
    arr.frombytes(p.stdout or b"")
    return 16000, [v / 32768.0 for v in arr]


def _decode(source: Path, max_seconds: float, language: str = "") -> list[dict]:
    rec = _recognizer(language)
    if rec is None:
        raise RuntimeError("Whisper model not available on this device")
    sr, samples = _pcm16(source, max_seconds)
    if len(samples) < sr // 2:
        return []
    stream = rec.create_stream()
    stream.accept_waveform(sr, samples)
    rec.decode_stream(stream)
    res = stream.result
    stamps = list(res.segment_timestamps or [])
    texts = list(res.segment_texts or [])
    words: list[dict] = []
    # segment_timestamps holds start/end pairs for each segment_texts entry
    for i, seg in enumerate(texts):
        s = stamps[i * 2] if i * 2 < len(stamps) else i * 2.0
        e = stamps[i * 2 + 1] if i * 2 + 1 < len(stamps) else s + 2.0
        if e <= s:
            e = s + 1.5
        toks = [t.strip(".,!?;:\"\'()[]{}") for t in seg.split()]
        toks = [t for t in toks if t]
        if not toks:
            continue
        step = (e - s) / len(toks)
        for j, tok in enumerate(toks):
            words.append({"text": tok, "start": round(s + j * step, 3), "end": round(s + (j + 1) * step, 3)})
    if not words and res.text:
        toks = [t.strip(".,!?;:\"\'") for t in re.split(r"\s+", res.text) if t.strip()]
        dur = len(samples) / sr
        step = dur / max(1, len(toks))
        words = [{"text": t, "start": round(i * step, 3), "end": round((i + 1) * step, 3)} for i, t in enumerate(toks)]
    return words


def transcribe(source: Path, max_seconds: float = 300.0, language: str = "") -> list[dict]:
    """Return timed words [{'text','start','end'}] from speech, in a worker process."""
    if not available():
        raise RuntimeError("Whisper model not available on this device")
    p = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), str(source), str(max_seconds), language or ""],
        capture_output=True, text=True, timeout=max(600, max_seconds + 300),
    )
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "Whisper worker failed").strip()[-300:])
    return json.loads(p.stdout.strip().splitlines()[-1])


if __name__ == "__main__":
    print(json.dumps(_decode(Path(sys.argv[1]), float(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else "")))
