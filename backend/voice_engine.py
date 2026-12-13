"""
Local speech-to-text.

Preference order:
0. NVIDIA Parakeet TDT 0.6B v3 on MLX (Apple GPU) for voice-mode WAV audio —
   several times faster than Whisper with comparable English accuracy
   (https://huggingface.co/mlx-community/parakeet-tdt-0.6b-v3).
1. MLX Whisper (Apple Silicon GPU) when ffmpeg is installed — needed to decode
   browser audio (webm/m4a).
2. faster-whisper on CPU (int8), which decodes audio itself via PyAV.

Models load once and stay cached. Both engines first try local files only, so
nothing is downloaded silently; run `python -m backend.setup_offline` once while
online to fetch the voice model.
"""

from __future__ import annotations

import os
import shutil
import threading

# large-v3-turbo: near large-v3 accuracy (good with Indian English) at a fraction of the time.
MLX_MODEL = os.getenv("NEXUS_MLX_WHISPER", "mlx-community/whisper-large-v3-turbo")
FASTER_MODEL = os.getenv("NEXUS_WHISPER_MODEL", "base")

PARAKEET_MODEL = os.getenv("NEXUS_PARAKEET", "mlx-community/parakeet-tdt-0.6b-v3")

_lock = threading.Lock()
_faster_model = None
_parakeet = None
_parakeet_lock = threading.Lock()


def _parakeet_installed() -> bool:
    try:
        import parakeet_mlx  # noqa: F401
    except ImportError:
        return False
    return True


def _parakeet_model(allow_download: bool = False):
    """Load Parakeet once; only from local files unless setup asks to download."""
    global _parakeet
    with _parakeet_lock:
        if _parakeet is None:
            from huggingface_hub import snapshot_download
            from parakeet_mlx import from_pretrained

            path = snapshot_download(PARAKEET_MODEL, local_files_only=not allow_download)
            _parakeet = from_pretrained(path)
        return _parakeet


# MLX keeps GPU streams per thread, so the model must be loaded and run on one
# thread. All Parakeet work goes through this single worker.
from concurrent.futures import ThreadPoolExecutor

_parakeet_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="parakeet")
_parakeet_error: str | None = None


def parakeet_text(audio) -> str:
    """16 kHz float32 mono samples → text (runs on the Parakeet worker thread)."""
    global _parakeet_error
    try:
        text = _parakeet_worker.submit(_parakeet_text, audio).result(timeout=120)
        _parakeet_error = None
        return text
    except Exception as error:
        _parakeet_error = f"{error.__class__.__name__}: {error}"[:300]
        raise


def _parakeet_text(audio) -> str:
    import mlx.core as mx
    from parakeet_mlx.audio import get_logmel

    model = _parakeet_model()
    rate = model.preprocessor_config.sample_rate
    if rate != 16000:
        import numpy as np

        target = int(len(audio) * rate / 16000)
        audio = np.interp(np.linspace(0, len(audio), target, endpoint=False), np.arange(len(audio)), audio).astype("float32")
    mel = get_logmel(mx.array(audio), model.preprocessor_config)
    with _parakeet_lock:
        results = model.generate(mel)
    return " ".join((r.text or "").strip() for r in results).strip()


def _mlx_installed() -> bool:
    try:
        import mlx_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def _mlx_available() -> bool:
    """MLX for compressed audio (webm/m4a) needs ffmpeg to decode it."""
    return bool(shutil.which("ffmpeg")) and _mlx_installed()


_local_model_path: str | None = None


def _mlx_model_ref() -> str:
    """Use the locally cached model folder when present, so no network is touched."""
    global _local_model_path
    if _local_model_path is None:
        try:
            from huggingface_hub import snapshot_download

            _local_model_path = snapshot_download(MLX_MODEL, local_files_only=True)
        except Exception:
            _local_model_path = ""
    return _local_model_path or MLX_MODEL


def _read_wav(path: str):
    """16-bit PCM WAV → float32 mono at 16 kHz (what Whisper expects)."""
    import wave

    import numpy as np

    with wave.open(path, "rb") as wav:
        channels, width, rate = wav.getnchannels(), wav.getsampwidth(), wav.getframerate()
        frames = wav.readframes(wav.getnframes())
    if width != 2:
        raise ValueError("Expected 16-bit WAV")
    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        target = int(len(audio) * 16000 / rate)
        audio = np.interp(np.linspace(0, len(audio), target, endpoint=False), np.arange(len(audio)), audio).astype(np.float32)
    return audio


def transcribe_audio(audio_path: str):
    """Transcribe an audio file using local MLX Whisper (kept from v1)."""
    if not os.path.isfile(audio_path):
        return {"success": False, "text": "", "message": "Audio file not found."}
    try:
        import mlx_whisper

        result = mlx_whisper.transcribe(
            audio_path,
            path_or_hf_repo=MLX_MODEL,
            language="en",
            temperature=0.0,
            verbose=False,
        )
        return {
            "success": True,
            "text": result.get("text", "").strip(),
            "message": "Transcription completed.",
            "engine": "mlx-whisper",
        }
    except Exception as error:
        return {"success": False, "text": "", "message": str(error)}


def _get_faster_model(allow_download: bool):
    global _faster_model
    with _lock:
        if _faster_model is None:
            from faster_whisper import WhisperModel

            _faster_model = WhisperModel(
                FASTER_MODEL,
                device="cpu",
                compute_type="int8",
                local_files_only=not allow_download,
            )
        return _faster_model


def transcribe(audio_path: str, allow_download: bool = False) -> dict:
    # Fastest path: WAV from voice mode → Parakeet on the GPU.
    if audio_path.endswith(".wav") and _parakeet_installed():
        try:
            return {"success": True, "text": parakeet_text(_read_wav(audio_path)), "engine": "parakeet (GPU)"}
        except Exception:
            pass  # not downloaded yet or failed: Whisper below
    # Fast path: WAV from the voice mode → MLX Whisper on the GPU, no ffmpeg needed.
    if audio_path.endswith(".wav") and _mlx_installed():
        try:
            import mlx_whisper

            result = mlx_whisper.transcribe(
                _read_wav(audio_path), path_or_hf_repo=_mlx_model_ref(),
                language="en", temperature=0.0, condition_on_previous_text=False, verbose=None,
            )
            return {"success": True, "text": result.get("text", "").strip(), "engine": "mlx-whisper (GPU)"}
        except Exception:
            pass  # model not downloaded or failed: fall back to the CPU engine below
    if _mlx_available():
        result = transcribe_audio(audio_path)
        if result["success"]:
            return result

    try:
        model = _get_faster_model(allow_download)
    except ImportError:
        return {
            "success": False,
            "text": "",
            "message": "No speech engine installed. Install faster-whisper in backend/.venv.",
        }
    except Exception as error:
        return {
            "success": False,
            "text": "",
            "message": (
                "The voice model is not downloaded yet. Connect to the internet once and run "
                "`python -m backend.setup_offline`. "
                f"({error.__class__.__name__})"
            ),
        }

    segments, info = model.transcribe(audio_path, beam_size=5, vad_filter=True)
    text = " ".join(s.text.strip() for s in segments if s.text.strip()).strip()
    return {
        "success": True,
        "text": text,
        "language": info.language,
        "engine": f"faster-whisper ({FASTER_MODEL})",
    }


def warm() -> None:
    """Load the speech model once in the background so the first voice command is quick."""
    if _parakeet_installed():
        try:
            import numpy as np

            parakeet_text(np.zeros(16000, dtype=np.float32))
            return
        except Exception:
            pass
    if not _mlx_installed():
        return
    try:
        import numpy as np
        import mlx_whisper

        mlx_whisper.transcribe(np.zeros(16000, dtype=np.float32), path_or_hf_repo=_mlx_model_ref(), language="en", verbose=None)
    except Exception:
        pass


def status() -> dict:
    return {
        "engine": "parakeet" if _parakeet is not None else ("mlx-whisper" if _mlx_installed() else "faster-whisper"),
        "parakeet": _parakeet_installed(),
        "parakeet_loaded": _parakeet is not None,
        "parakeet_error": _parakeet_error,
        "mlx_whisper": _mlx_installed(),
        "mlx_model": MLX_MODEL,
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "faster_whisper_loaded": _faster_model is not None,
    }
