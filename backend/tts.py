"""
Kokoro text-to-speech (82M-parameter model, Apache-2.0, runs on the Mac's CPU via ONNX).

Model files live in backend/models/kokoro/ and are downloaded once by
`python -m backend.setup_offline`. Speech is synthesised per sentence so the
voice can start talking while the rest of the answer is still being written.
"""

from __future__ import annotations

import io
import re
import threading
import wave
from pathlib import Path

from .core import BASE_DIR, logger

MODEL_DIR = BASE_DIR / "models" / "kokoro"
MODEL_FILE = MODEL_DIR / "kokoro-v1.0.onnx"
VOICES_FILE = MODEL_DIR / "voices-v1.0.bin"
MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx"
VOICES_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin"

DEFAULT_VOICE = "bm_george"   # calm British male — the "Jarvis" choice

# English voices worth offering (subset of Kokoro v1.0's voices).
VOICES = [
    {"id": "bm_george", "label": "George", "accent": "British", "gender": "male"},
    {"id": "bm_lewis", "label": "Lewis", "accent": "British", "gender": "male"},
    {"id": "bm_fable", "label": "Fable", "accent": "British", "gender": "male"},
    {"id": "bf_emma", "label": "Emma", "accent": "British", "gender": "female"},
    {"id": "bf_isabella", "label": "Isabella", "accent": "British", "gender": "female"},
    {"id": "am_michael", "label": "Michael", "accent": "American", "gender": "male"},
    {"id": "am_adam", "label": "Adam", "accent": "American", "gender": "male"},
    {"id": "af_heart", "label": "Heart", "accent": "American", "gender": "female"},
    {"id": "af_bella", "label": "Bella", "accent": "American", "gender": "female"},
    {"id": "af_nicole", "label": "Nicole", "accent": "American", "gender": "female"},
]

_kokoro = None
_load_error: str | None = None
_lock = threading.Lock()


def installed() -> bool:
    if not (MODEL_FILE.exists() and VOICES_FILE.exists()):
        return False
    try:
        import kokoro_onnx  # noqa: F401
    except ImportError:
        return False
    return True


def status() -> dict:
    return {
        "engine": "kokoro" if installed() else None,
        "loaded": _kokoro is not None,
        "error": _load_error,
        "model_files": MODEL_FILE.exists() and VOICES_FILE.exists(),
    }


def _engine():
    global _kokoro, _load_error
    if _kokoro is None:
        with _lock:
            if _kokoro is None:
                from kokoro_onnx import Kokoro

                _kokoro = Kokoro(str(MODEL_FILE), str(VOICES_FILE))
                _load_error = None
                logger.info("kokoro loaded")
    return _kokoro


def warm() -> None:
    """Load the voice model in the background so the first reply speaks instantly."""
    global _load_error
    if not installed():
        return
    try:
        synthesize("Ready.", DEFAULT_VOICE)
    except Exception as error:  # pragma: no cover - depends on local install
        _load_error = str(error)


def clean_for_speech(text: str) -> str:
    text = re.sub(r"```[\s\S]*?```", " I've put the code on screen. ", text)
    text = re.sub(r"\[(Source|D)\s*\d+\]|\[Memory\]", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)          # markdown links → text
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[*_`#>|]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    text = text.replace("&", " and ").replace("%", " percent").replace("₹", " rupees ")
    return re.sub(r"\s+", " ", text).strip()


def _lang_for(voice: str) -> str:
    return "en-gb" if voice.startswith("b") else "en-us"


def synthesize(text: str, voice: str = DEFAULT_VOICE, speed: float = 1.05) -> bytes:
    """Returns 16-bit mono WAV bytes."""
    import numpy as np

    spoken = clean_for_speech(text)
    if not spoken:
        raise ValueError("Nothing to say.")
    kokoro = _engine()
    with _lock:  # one synthesis at a time keeps CPU use predictable
        try:
            samples, rate = kokoro.create(spoken, voice=voice, speed=speed, lang=_lang_for(voice))
        except TypeError:  # older kokoro-onnx without the lang argument
            samples, rate = kokoro.create(spoken, voice=voice, speed=speed)
    pcm = (np.clip(np.asarray(samples, dtype=np.float32), -1, 1) * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(int(rate))
        out.writeframes(pcm.tobytes())
    return buffer.getvalue()


def download_models(progress=print) -> None:
    """Fetch model files (used by setup_offline)."""
    import httpx

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for url, target in ((MODEL_URL, MODEL_FILE), (VOICES_URL, VOICES_FILE)):
        if target.exists() and target.stat().st_size > 1_000_000:
            progress(f"  ✓ {target.name} already downloaded")
            continue
        partial = target.with_suffix(target.suffix + ".part")
        with httpx.stream("GET", url, follow_redirects=True, timeout=None) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length") or 0)
            done = 0
            with open(partial, "wb") as handle:
                for chunk in response.iter_bytes(1 << 20):
                    handle.write(chunk)
                    done += len(chunk)
                    if total:
                        print(f"\r  {target.name}: {done * 100 // total}%", end="", flush=True)
        partial.rename(target)
        progress(f"\n  ✓ {target.name}")


def available_voices() -> list[dict]:
    return VOICES
