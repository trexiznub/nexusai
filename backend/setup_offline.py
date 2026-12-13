"""
One-time offline setup. Run while connected to the internet:

    cd <your Nexus folder>
    backend/.venv/bin/python -m backend.setup_offline --fresh    # new install: best model for this Mac + voice
    backend/.venv/bin/python -m backend.setup_offline            # default models
    backend/.venv/bin/python -m backend.setup_offline --capable   # also an 8B model
    backend/.venv/bin/python -m backend.setup_offline --upgrade   # best Hugging Face model for this Mac

Downloads everything NEXUS needs so it then works with Wi-Fi switched off:
  • chat model(s), a fast non-reasoning model and the embedding model into Ollama
  • speech recognition (Whisper large-v3-turbo for the GPU) and the Kokoro voice
Afterwards nothing in NEXUS needs the network.
"""

from __future__ import annotations

import argparse
import json
import sys

import httpx

from .core import DEFAULT_MODEL, EMBED_MODEL, OLLAMA_URL
from . import model_catalog

CAPABLE_MODEL = "qwen3:8b"
# Non-reasoning version of the default model: answers immediately instead of
# thinking first. Nexus uses it automatically for Fast and Balanced replies.
FAST_MODEL = "qwen3:4b-instruct-2507-q4_K_M"


def pull(model: str) -> None:
    print(f"\n→ Pulling {model} into Ollama …")
    with httpx.stream("POST", f"{OLLAMA_URL}/api/pull", json={"model": model}, timeout=None) as response:
        response.raise_for_status()
        last = ""
        for line in response.iter_lines():
            if not line:
                continue
            event = json.loads(line)
            if event.get("error"):
                raise httpx.HTTPError(event["error"])
            status = event.get("status", "")
            total, done = event.get("total"), event.get("completed")
            if total and done:
                print(f"\r  {status}: {done / total * 100:5.1f}%", end="", flush=True)
            elif status != last:
                print(f"\n  {status}", end="", flush=True)
            last = status
    print(f"\n  ✓ {model} ready")


def setup_kokoro() -> None:
    import subprocess

    print("\n→ Installing the Kokoro voice engine (free, runs on this Mac) …")
    done = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "kokoro-onnx>=0.4"])
    if done.returncode != 0:
        print("  ! pip couldn't install kokoro-onnx — check your internet connection and run this again.")
        return
    from . import tts

    print("→ Downloading Kokoro voice model (≈330 MB) …")
    try:
        tts.download_models()
        tts.warm()
        print("  ✓ Kokoro voice ready" + (f" (warning: {tts.status()['error']})" if tts.status()["error"] else ""))
    except Exception as error:
        print(f"  ! Kokoro download failed: {error}")


def fetch_voice_model() -> None:
    print("\n→ Downloading the Whisper voice model …")
    try:
        from . import voice_engine

        voice_engine._get_faster_model(allow_download=True)
        print("  ✓ faster-whisper model cached")
    except Exception as error:
        print(f"  ! faster-whisper not prepared: {error}")
    try:
        from huggingface_hub import snapshot_download

        snapshot_download(voice_engine.MLX_MODEL)
        print("  ✓ MLX Whisper model cached")
    except Exception as error:
        print(f"  ! MLX Whisper not prepared: {error}")


def fetch_parakeet() -> None:
    print("\n→ Downloading Parakeet speech recognition (≈1.2 GB, fastest on Apple Silicon) …")
    try:
        import parakeet_mlx  # noqa: F401
        from huggingface_hub import snapshot_download

        from . import voice_engine

        snapshot_download(voice_engine.PARAKEET_MODEL)
        print("  ✓ Parakeet ready")
    except ImportError:
        print("  ! parakeet-mlx isn't installed (needs an Apple Silicon Mac); Whisper will be used instead.")
    except Exception as error:
        print(f"  ! Parakeet not prepared: {error}")


def _ram_gb() -> float:
    import subprocess

    try:
        return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout.strip()) / 1024 ** 3
    except (ValueError, OSError):
        return 16


def upgrade_model() -> None:
    """Pull the best Hugging Face pick for this Mac and make it the active model."""
    from .core import initialize_database, set_setting

    ram = _ram_gb()
    entry = model_catalog.best_for(ram)
    print(f"\n→ This Mac has {ram:.0f} GB of memory. Best model: {entry['name']} ({entry['hf_url']})")
    for source in entry["sources"]:
        try:
            pull(source)
        except httpx.HTTPError as error:
            print(f"\n  ! {source} unavailable ({error}); trying the next source …")
            continue
        initialize_database()
        set_setting("active_model", source)
        set_setting("quick_model", "")
        set_setting("deep_model", "")
        print(f"  ✓ Nexus now uses {source} for every mode (thinking switches on for Thorough).")
        print("    Restart the engine to load it:  bash nexus-engine.sh restart")
        return
    print("  ! Couldn't download it. Update Ollama (https://ollama.com/download) and run this again.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--capable", action="store_true", help=f"also pull {CAPABLE_MODEL}")
    parser.add_argument("--upgrade", action="store_true", help="download the best Hugging Face model for this Mac and switch to it")
    parser.add_argument("--fresh", action="store_true", help="new install: embedding model, the best chat model for this Mac, and voice")
    parser.add_argument("--skip-voice", action="store_true")
    args = parser.parse_args()

    try:
        httpx.get(f"{OLLAMA_URL}/api/version", timeout=3).raise_for_status()
    except httpx.HTTPError:
        print("Ollama is not running. Open the Ollama app first (https://ollama.com).")
        return 1

    if args.upgrade:
        upgrade_model()
        return 0

    if args.fresh:
        pull(EMBED_MODEL)
        upgrade_model()
        if not args.skip_voice:
            fetch_voice_model()
            fetch_parakeet()
            setup_kokoro()
        print("\nAll set. Nexus can now run fully offline.")
        return 0

    for model in [DEFAULT_MODEL, EMBED_MODEL] + ([CAPABLE_MODEL] if args.capable else []):
        try:
            pull(model)
        except httpx.HTTPError as error:
            print(f"\n  ! Couldn't pull {model}: {error}")
    try:
        pull(FAST_MODEL)
    except httpx.HTTPError:
        print(f"\n  ! Couldn't pull {FAST_MODEL}. Pick any non-reasoning model in Settings → AI models → Quick answers.")
    if not args.skip_voice:
        fetch_voice_model()
        setup_kokoro()
    print("\nAll set. NEXUS can now run fully offline.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
