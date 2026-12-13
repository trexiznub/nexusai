"""
Recommended local models, picked from Hugging Face for Nexus on Apple Silicon.

Every entry runs fully offline in Ollama once downloaded. `sources` lists the
Ollama tags to try in order: Ollama's own library first, then the same weights
straight from Hugging Face (Ollama can pull any GGUF repo as hf.co/<repo>:<quant>).

Why the Qwen3.5 family:
- Hybrid thinking: one model answers instantly (thinking off) for Fast/Balanced
  and reasons step by step (thinking on) for Thorough. One model in memory, no
  reloads when switching modes.
- Strong tool calling, which is what Mac control uses.
- Hybrid attention (Gated DeltaNet): only 1 in 4 layers keeps a full KV cache,
  so a long context for reading many documents costs very little memory.
- Apache-2.0, free.
"""

from __future__ import annotations

GB = 1024 ** 3

CATALOG = [
    {
        "id": "qwen3.5-9b",
        "name": "Qwen3.5 9B",
        "summary": "Best all-rounder for a 16 GB Mac. Instant answers, step-by-step reasoning in Thorough mode, reliable tool use.",
        "sources": ["qwen3.5:9b", "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"],
        "download_bytes": int(5.7 * GB),
        "min_ram_gb": 16,
        "recommended_for": [16, 24],
        "hf_url": "https://huggingface.co/unsloth/Qwen3.5-9B-GGUF",
    },
    {
        "id": "qwen3.5-4b",
        "name": "Qwen3.5 4B",
        "summary": "Light and quick. A newer replacement for Qwen3 4B, for 8 GB Macs or saving battery.",
        "sources": ["qwen3.5:4b", "hf.co/unsloth/Qwen3.5-4B-GGUF:Q4_K_M"],
        "download_bytes": int(2.7 * GB),
        "min_ram_gb": 8,
        "recommended_for": [8],
        "hf_url": "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF",
    },
    {
        "id": "qwen3.6-35b-a3b",
        "name": "Qwen3.6 35B-A3B",
        "summary": "Much smarter mixture-of-experts model that still runs at small-model speed. Needs a 32 GB Mac or more.",
        "sources": ["qwen3.6:35b-a3b", "hf.co/unsloth/Qwen3.6-35B-A3B-GGUF:UD-Q4_K_M"],
        "download_bytes": int(22.1 * GB),
        "min_ram_gb": 32,
        "recommended_for": [32, 48, 64, 96, 128],
        "hf_url": "https://huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF",
    },
]


def by_id(model_id: str) -> dict | None:
    return next((m for m in CATALOG if m["id"] == model_id), None)


def best_for(ram_gb: float) -> dict:
    """The strongest catalog model that fits comfortably in this much memory."""
    fitting = [m for m in CATALOG if m["min_ram_gb"] <= ram_gb]
    if not fitting:
        return by_id("qwen3.5-4b")
    return max(fitting, key=lambda m: m["min_ram_gb"])


def matches(entry: dict, installed_name: str) -> bool:
    name = installed_name.lower()
    return any(name == s.lower() or name == f"{s.lower()}:latest" or name.startswith(s.lower() + "-")
               for s in entry["sources"])
