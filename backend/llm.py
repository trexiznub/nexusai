"""
Local inference engine (Ollama, which runs llama.cpp with Metal on Apple Silicon).

Design notes
- One shared HTTP client: connection reuse to 127.0.0.1:11434.
- Real token streaming (/api/chat with stream=true). The previous version asked
  for a JSON schema and waited for the whole answer, so the first word only
  appeared after the full reply was generated.
- A single context size for every mode. Ollama reloads a model whenever num_ctx
  changes, so switching "balanced"/"deep" used to cost a full model reload.
- Thinking is disabled for qwen3-style models and any stray <think> blocks are
  filtered from the stream.
"""

from __future__ import annotations

import json
import re
import time
from typing import AsyncIterator

import httpx

from .core import EMBED_MODEL, OLLAMA_URL, get_setting, logger, set_setting

# One context size for every request (changing it forces Ollama to reload the
# model). 12k tokens holds a long conversation plus ~8 document passages;
# with OLLAMA_KV_CACHE_TYPE=q8_0 this costs roughly 1 GB on a 4B model.
CONTEXT_TOKENS = 12288

MODE_SETTINGS = {
    # Same num_ctx everywhere → no reloads when switching modes.
    "fast": {"num_predict": 640, "temperature": 0.4, "top_p": 0.9},
    "balanced": {"num_predict": 1400, "temperature": 0.5, "top_p": 0.9},
    "deep": {"num_predict": 3072, "temperature": 0.35, "top_p": 0.9},
}

# Hybrid-thinking models (Qwen3.5 and newer): thinking can be switched per
# request, so one model serves every mode. Sampling follows the Qwen3.5 model
# card ("Best Practices"); presence_penalty stops the repetition loops small
# models fall into. Thorough mode thinks, so it needs room for the reasoning.
HYBRID_FAMILIES = re.compile(r"qwen3\.[5-9]|qwen3\.\d{2}|qwen4", re.I)
HYBRID_MODE_SETTINGS = {
    "fast": {"think": False, "num_predict": 700, "temperature": 0.7, "top_p": 0.8, "top_k": 20, "presence_penalty": 1.5},
    "balanced": {"think": False, "num_predict": 1600, "temperature": 0.7, "top_p": 0.8, "top_k": 20, "presence_penalty": 1.5},
    "deep": {"think": True, "num_predict": 8192, "temperature": 1.0, "top_p": 0.95, "top_k": 20, "presence_penalty": 1.5},
}
# Only 1 in 4 layers of these models keeps a full KV cache, so a 16k window
# stays small on a 16 GB Mac while holding more passages than the old 12k window.
HYBRID_CONTEXT_TOKENS = 16384


def is_hybrid(model: str | None) -> bool:
    return bool(model and HYBRID_FAMILIES.search(model))


def context_for(model: str | None) -> int:
    return HYBRID_CONTEXT_TOKENS if is_hybrid(model) else CONTEXT_TOKENS


def mode_settings(model: str | None, mode: str) -> dict:
    table = HYBRID_MODE_SETTINGS if is_hybrid(model) else MODE_SETTINGS
    return table.get(mode, table["balanced"])

_client: httpx.AsyncClient | None = None

# Runtime state used by the status indicator.
STATE = {
    "loading_model": None,       # model currently being loaded into memory
    "last_tokens_per_second": None,
    "last_model": None,
}


def client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            base_url=OLLAMA_URL,
            timeout=httpx.Timeout(connect=3.0, read=600.0, write=60.0, pool=10.0),
        )
    return _client


async def close_client() -> None:
    if _client is not None and not _client.is_closed:
        await _client.aclose()


# ------------------------------------------------------------------
# Model discovery
# ------------------------------------------------------------------


def _describe(model: dict) -> dict:
    details = model.get("details") or {}
    name = model.get("name") or model.get("model", "")
    size = int(model.get("size") or 0)
    families = details.get("families") or [details.get("family") or ""]
    is_embedding = any("bert" in (f or "") for f in families) or "embed" in name
    return {
        "name": name,
        "size_bytes": size,
        "parameter_size": details.get("parameter_size", ""),
        "quantization": details.get("quantization_level", ""),
        "family": details.get("family", ""),
        "is_embedding": is_embedding,
    }


async def list_models() -> list[dict]:
    response = await client().get("/api/tags", timeout=4.0)
    response.raise_for_status()
    models = [_describe(m) for m in response.json().get("models", [])]
    models.sort(key=lambda m: m["size_bytes"])
    return models


async def loaded_models() -> list[dict]:
    """Models currently resident in memory (/api/ps)."""
    try:
        response = await client().get("/api/ps", timeout=3.0)
        response.raise_for_status()
    except httpx.HTTPError:
        return []
    result = []
    for m in response.json().get("models", []):
        result.append({
            "name": m.get("name"),
            "size_vram": m.get("size_vram", 0),
            "expires_at": m.get("expires_at"),
        })
    return result


async def ollama_alive() -> bool:
    try:
        response = await client().get("/api/version", timeout=2.0)
        return response.status_code == 200
    except httpx.HTTPError:
        return False


async def warmup(model: str, keep_alive: str) -> None:
    """Load a model into memory so the first reply is fast."""
    STATE["loading_model"] = model
    try:
        response = await client().post(
            "/api/generate",
            # Same num_ctx as chat requests, otherwise the first message reloads the model.
            json={"model": model, "prompt": "", "keep_alive": keep_alive, "options": {"num_ctx": context_for(model)}},
            timeout=httpx.Timeout(300.0),
        )
        response.raise_for_status()
    finally:
        STATE["loading_model"] = None


async def unload(model: str) -> None:
    await client().post(
        "/api/generate", json={"model": model, "prompt": "", "keep_alive": 0}
    )


# ------------------------------------------------------------------
# Embeddings
# ------------------------------------------------------------------


EMBED_SCHEME = "prefixed-v2"  # v2: passages embedded with file name + location


def _prefix(kind: str) -> str:
    # nomic-embed-text is trained with task prefixes; without them, unrelated
    # texts look deceptively similar (e.g. "hello" matching a CV).
    if "nomic" not in EMBED_MODEL:
        return ""
    return "search_query: " if kind == "query" else "search_document: "


async def embed_many(texts: list[str], batch_size: int = 16, kind: str = "document") -> list[list[float]]:
    """Batch embeddings — one request per batch instead of one per chunk."""
    vectors: list[list[float]] = []
    prefix = _prefix(kind)
    for start in range(0, len(texts), batch_size):
        batch = [prefix + t for t in texts[start:start + batch_size]]
        response = await client().post(
            "/api/embed",
            json={"model": EMBED_MODEL, "input": batch, "keep_alive": "30m"},
            timeout=httpx.Timeout(120.0),
        )
        response.raise_for_status()
        embeddings = response.json().get("embeddings") or []
        if len(embeddings) != len(batch):
            raise ValueError("Embedding model returned an unexpected number of vectors.")
        vectors.extend(embeddings)
    return vectors


async def embed(text: str, kind: str = "document") -> list[float]:
    return (await embed_many([text], kind=kind))[0]


# ------------------------------------------------------------------
# Streaming chat
# ------------------------------------------------------------------


class ThinkFilter:
    """
    Removes model reasoning from a token stream.

    Handles both well-formed <think>…</think> blocks and the common case where
    the chat template opens the block itself, so the stream contains only the
    reasoning followed by an orphan </think>. The first ~400 characters are held
    back briefly so an orphan tag can be caught before anything is shown; if one
    appears later, `feed` reports a reset so the client discards what it showed.
    """

    PROBE_CHARS = 160
    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self, probe: bool = True) -> None:
        self.buffer = ""
        self.inside = False
        self.probing = probe
        self.orphan = False

    def feed(self, text: str) -> tuple[str, bool]:
        self.buffer += text
        reset = False
        if not self.inside:
            close = self.buffer.find(self.CLOSE)
            open_ = self.buffer.find(self.OPEN)
            if close != -1 and (open_ == -1 or close < open_):
                # Everything before an orphan </think> was reasoning.
                self.buffer = self.buffer[close + len(self.CLOSE):].lstrip()
                self.orphan = True
                reset = not self.probing
                self.probing = False
        if self.probing:
            if self.OPEN in self.buffer or len(self.buffer) >= self.PROBE_CHARS:
                self.probing = False
            else:
                return "", reset
        return self._drain(), reset

    def _held_tail(self) -> int:
        for tag in (self.OPEN, self.CLOSE):
            for i in range(len(tag) - 1, 0, -1):
                if self.buffer.endswith(tag[:i]):
                    return i
        return 0

    def _drain(self) -> str:
        out = []
        while self.buffer:
            if self.inside:
                end = self.buffer.find(self.CLOSE)
                if end == -1:
                    self.buffer = self.buffer[-len(self.CLOSE):]
                    break
                self.buffer = self.buffer[end + len(self.CLOSE):].lstrip()
                self.inside = False
            else:
                start = self.buffer.find(self.OPEN)
                if start == -1:
                    keep = self._held_tail()
                    cut = len(self.buffer) - keep
                    out.append(self.buffer[:cut])
                    self.buffer = self.buffer[cut:]
                    break
                out.append(self.buffer[:start])
                self.buffer = self.buffer[start + len(self.OPEN):]
                self.inside = True
        return "".join(out)

    def flush(self) -> str:
        rest = "" if self.inside else self.buffer
        self.buffer = ""
        return rest


# Model families that reason before answering. For these, Ollama is asked to
# deliver the reasoning on its own channel so it never mixes with the reply.
REASONING_FAMILIES = re.compile(r"^(qwen3(?!.*instruct)|deepseek-r1|qwq|magistral|phi4-reasoning|gpt-oss)", re.I)


def _thinking_models() -> set[str]:
    return set(get_setting("thinking_models", []) or [])


def uses_thinking_channel(model: str) -> bool:
    if is_hybrid(model):
        return False  # decided per request (see mode_settings)
    return bool(REASONING_FAMILIES.match(model)) or model in _thinking_models()


def is_reasoning_model(model: str) -> bool:
    """Always thinks before answering (so it's slow to the first word)."""
    return uses_thinking_channel(model)


async def model_for_mode(mode: str, active: str) -> str:
    """
    Fast/Balanced answers go to a non-reasoning model when one is installed —
    reasoning models spend several seconds thinking before the first word.
    Thorough uses the active model (which may reason). An explicit choice in
    Settings ("quick_model") always wins.
    """
    if mode == "deep":
        return get_setting("deep_model") or active
    chosen = get_setting("quick_model")
    if chosen:
        return chosen
    if is_hybrid(active):
        return active  # same model, thinking switched off — nothing extra in memory
    if not is_reasoning_model(active):
        return active
    try:
        installed = [m["name"] for m in await list_models() if not m["is_embedding"]]
    except Exception:
        return active
    family = active.split(":")[0]
    same_family = [n for n in installed if n.startswith(family) and "instruct" in n]
    any_instruct = [n for n in installed if not is_reasoning_model(n)]
    return (same_family or any_instruct or [active])[0]


def _remember_thinking_model(model: str) -> None:
    models = _thinking_models()
    if model not in models:
        models.add(model)
        set_setting("thinking_models", sorted(models))
        logger.info("model %s always reasons; using separate thinking channel from now on", model)


async def stream_chat(
    model: str,
    messages: list[dict],
    mode: str = "balanced",
    keep_alive: str = "30m",
) -> AsyncIterator[dict]:
    """
    Yields events:
      {"type": "status", "state": "loading"|"thinking"|"generating"}
      {"type": "token", "text": "..."}
      {"type": "reset"}            (discard text shown so far — it was reasoning)
      {"type": "done", "stats": {...}}
    """
    settings = mode_settings(model, mode)
    hybrid = is_hybrid(model)
    # Models that always reason get a separate "thinking" channel so the
    # reasoning never mixes with the answer. Hybrid models think only in Thorough.
    thinking_channel = settings["think"] if hybrid else uses_thinking_channel(model)
    options = {"num_ctx": context_for(model)}
    options.update({k: v for k, v in settings.items() if k != "think"})
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "think": thinking_channel,
        "keep_alive": keep_alive,
        "options": options,
    }

    resident = {m["name"] for m in await loaded_models()}
    if model not in resident:
        STATE["loading_model"] = model
        yield {"type": "status", "state": "loading"}

    # With a separate thinking channel (or a hybrid model told not to think) the
    # content is clean, so nothing is held back; stray tags are still filtered.
    think_filter = ThinkFilter(probe=not (thinking_channel or hybrid))
    started = time.perf_counter()
    first_token_at = None
    announced_thinking = False
    stats: dict = {}

    attempt_payload = payload
    for attempt in range(2):
        try:
            async with client().stream("POST", "/api/chat", json=attempt_payload) as response:
                if response.status_code >= 400:
                    detail = (await response.aread()).decode("utf-8", "replace")[:500]
                    # Models without a thinking switch reject "think".
                    if attempt == 0 and "think" in detail.lower():
                        attempt_payload = {k: v for k, v in payload.items() if k != "think"}
                        continue
                    raise RuntimeError(f"Ollama returned HTTP {response.status_code}: {detail}")

                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("error"):
                        raise RuntimeError(chunk["error"])

                    message = chunk.get("message") or {}
                    if message.get("thinking") and not announced_thinking:
                        announced_thinking = True
                        STATE["loading_model"] = None
                        yield {"type": "status", "state": "thinking"}
                    piece = message.get("content", "")
                    if piece:
                        visible, reset = think_filter.feed(piece)
                        if reset:
                            yield {"type": "reset"}
                        if visible:
                            if first_token_at is None:  # noqa: SIM102
                                first_token_at = time.perf_counter()
                                STATE["loading_model"] = None
                                yield {"type": "status", "state": "generating"}
                            yield {"type": "token", "text": visible}

                    if chunk.get("done"):
                        eval_count = chunk.get("eval_count") or 0
                        eval_ns = chunk.get("eval_duration") or 0
                        tps = (eval_count / (eval_ns / 1e9)) if eval_ns else None
                        stats = {
                            "model": model,
                            "tokens": eval_count,
                            "tokens_per_second": round(tps, 1) if tps else None,
                            "first_token_ms": round((first_token_at - started) * 1000)
                            if first_token_at else None,
                            "total_ms": round((time.perf_counter() - started) * 1000),
                        }
                        STATE["last_tokens_per_second"] = stats["tokens_per_second"]
                        STATE["last_model"] = model
                break
        finally:
            STATE["loading_model"] = None

    tail = think_filter.flush()
    if tail:
        if first_token_at is None:
            first_token_at = time.perf_counter()
            yield {"type": "status", "state": "generating"}
        yield {"type": "token", "text": tail}
    if think_filter.orphan and not hybrid:
        _remember_thinking_model(model)
    logger.info(
        "chat model=%s tokens=%s tps=%s first_token_ms=%s",
        model, stats.get("tokens"), stats.get("tokens_per_second"), stats.get("first_token_ms"),
    )
    yield {"type": "done", "stats": stats}


async def complete(model: str, messages: list[dict] | str, keep_alive: str = "30m", mode: str = "fast") -> str:
    """Non-streaming helper for internal jobs (per-document reading, summaries)."""
    if isinstance(messages, str):
        messages = [{"role": "user", "content": messages}]
    parts = []
    async for event in stream_chat(model, messages, mode=mode, keep_alive=keep_alive):
        if event["type"] == "reset":
            parts.clear()
        elif event["type"] == "token":
            parts.append(event["text"])
    return "".join(parts).strip()

