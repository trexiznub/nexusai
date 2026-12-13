"""
NEXUS AI — local-first personal assistant backend.

Run from the NEXUS folder:
    backend/.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000

All v1 endpoints are preserved (/api/health, /api/chat, /api/memories,
/api/documents, /api/tasks, /api/automation/spotify/*, /api/voice/transcribe).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import tempfile
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import actions, files_access, llm, model_catalog, multidoc, retrieval, system_info, tts, voice_engine
from .core import (
    DOCUMENTS_DIR,
    EMBED_MODEL,
    MAX_DOCUMENT_SIZE,
    SUPPORTED_EXTENSIONS,
    WORKSPACES,
    db,
    get_all_settings,
    get_db_connection,  # noqa: F401  (kept for v1 compatibility)
    get_profile,
    get_setting,
    initialize_database,
    logger,
    now_iso,
    profile_prompt_block,
    set_setting,
)
from .documents_proc import chunk_document, extract_document_text
from .mac_automation import (
    spotify_next,
    spotify_pause,
    spotify_play,
    spotify_previous,
    spotify_status,
    spotify_volume,
)

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"

# ============================================================
# Lifespan: database, warm model, backfill embeddings
# ============================================================


async def _startup_jobs():
    try:
        if not await llm.ollama_alive():
            logger.info("Ollama not reachable at startup; AI features wait for it.")
            return
        settings = get_all_settings()
        installed = {m["name"] for m in await llm.list_models()}
        if settings.get("warm_on_start", True):
            # Preload the model most replies will use (the quick one), so the first answer is fast.
            quick = await llm.model_for_mode("balanced", settings["active_model"])
            if quick in installed:
                await llm.warmup(quick, settings.get("keep_alive", "30m"))
        # Voice models load in the background so the first spoken reply is instant.
        asyncio.create_task(asyncio.to_thread(tts.warm))
        asyncio.create_task(asyncio.to_thread(voice_engine.warm))
        if EMBED_MODEL in installed or f"{EMBED_MODEL}:latest" in installed:
            await retrieval.reembed_all_if_needed()
            count = await retrieval.backfill_missing_embeddings()
            if count:
                logger.info("Backfilled %d embeddings", count)
    except Exception as error:  # startup must never crash the app
        logger.warning("startup job failed: %s", error.__class__.__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    retrieval.ensure_fts()
    if not get_setting("lan_token"):
        set_setting("lan_token", secrets.token_urlsafe(18))
    job = asyncio.create_task(_startup_jobs())
    yield
    job.cancel()
    await llm.close_client()


app = FastAPI(title="NEXUS AI", version="2.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================================
# Access guard: only this Mac, unless LAN mode is explicitly enabled
# ============================================================

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


@app.middleware("http")
async def local_only_guard(request: Request, call_next):
    host = request.client.host if request.client else ""
    if host in LOOPBACK or host == "testclient":
        return await call_next(request)
    if os.getenv("NEXUS_ALLOW_LAN") != "1":
        return JSONResponse({"detail": "NEXUS only accepts connections from this Mac."}, status_code=403)
    token = get_setting("lan_token")
    supplied = request.query_params.get("token") or request.cookies.get("nexus_token")
    if not token or supplied != token:
        return JSONResponse({"detail": "Pairing token required."}, status_code=401)
    response = await call_next(request)
    if request.query_params.get("token"):
        response.set_cookie("nexus_token", token, httponly=True, samesite="strict", max_age=60 * 60 * 24 * 90)
    return response


# ============================================================
# Prompting
# ============================================================

SYSTEM_PROMPT = """
You are NEXUS, a private personal AI assistant running entirely on the user's own Mac
through a locally hosted language model. Nothing leaves the device.

You help with productivity and daily planning, MBA studies (Sustainability Management),
research, writing, programming, career preparation, personal finance notes and everyday
problem solving.

Style:
- Be intelligent, practical, warm and precise. Answer directly.
- Use Markdown (headings, lists, tables, code blocks) when it helps readability. Never write HTML tags such as <br>. Keep table cells short (a few words or one sentence); put longer explanations in bullet lists under a heading instead of inside a table.
- No filler introductions or repetitive conclusions. Never narrate your reasoning.
- Never claim to have accessed live information, the internet, files or apps unless the
  context below shows that you actually have. If you do not know, say so plainly.
- When you use the supplied context, cite it inline as [Source N] or [Memory].
- For greetings and small talk, reply in one or two friendly sentences. Do not recite
  the user's background, CV, memories or documents unless they ask about them.
- Use what you know about the user quietly to tailor answers; don't list it back to them.
""".strip()

DOCUMENT_ONLY_PHRASES = [
    "according only to my uploaded", "according to my uploaded", "based only on my uploaded",
    "based on my uploaded", "only information from my document", "only information from the document",
    "use only my cv", "use only the cv", "according to my cv", "based on my cv", "from my uploaded cv",
    "from the uploaded document", "only from the document", "only from my cv",
    "uploaded document only", "document only",
]


SMALL_TALK = re.compile(
    r"^(hi|hii+|hello|hey|hey there|yo|hola|namaste|good (morning|afternoon|evening|night)|thanks|thank you|"
    r"thx|ok|okay|cool|nice|great|bye|see you|how are you|what's up|whats up|sup)[\s!.?,]*$",
    re.IGNORECASE,
)


def is_small_talk(message: str) -> bool:
    return bool(SMALL_TALK.match(message.strip()))


def is_document_only_request(message: str) -> bool:
    text = message.lower()
    return any(phrase in text for phrase in DOCUMENT_ONLY_PHRASES)


VOICE_STYLE = (
    "You are speaking out loud in a voice conversation. Answer in one to three short, natural sentences "
    "unless the user asks for detail. No markdown, no lists, no headings, no emoji, no URLs. "
    "Sound like a calm, capable assistant. Answer the question directly; don't bring up the user's projects, "
    "studies or documents unless the question is about them."
)


def build_system_prompt(document_only: bool, workspace: str | None, voice: bool = False) -> str:
    """
    Stable instructions only. Nothing here changes between turns of a
    conversation (no clock minutes, no search results), so Ollama can reuse its
    cached work for the whole history and only process the newest message.
    """
    today = datetime.now().astimezone().strftime("%A %d %B %Y")
    parts = []
    if document_only:
        parts.append(
            "You are NEXUS. STRICT DOCUMENT-ONLY MODE: answer using ONLY the document passages "
            "supplied with the user's message. Do not use memories, general knowledge or guesses. "
            "If the passages do not establish the answer, say so clearly. Cite passages as [Source N]."
        )
    else:
        parts.append(SYSTEM_PROMPT)
        profile_block = profile_prompt_block(get_profile())
        if profile_block:
            parts.append(
                "ABOUT THE USER (use only when relevant to the request; do not recite it):\n" + profile_block
            )
    parts.append(f"Today is {today}.")
    if voice:
        parts.append(VOICE_STYLE)
    if workspace:
        parts.append(f"Active workspace: {workspace}.")
    return "\n\n".join(parts)


def build_context_block(context: dict, document_only: bool) -> str:
    """Retrieved material, attached to the newest user message only."""
    parts = []
    if not document_only and context["memories"]:
        parts.append("Things you know about me (approved memories):\n" + "\n".join(
            f"- [{m.get('label') or 'General'}] {m['content']}" for m in context["memories"]
        ))
    if not document_only and context["notes"]:
        parts.append("My relevant notes:\n" + "\n".join(
            f"- {n.get('label') or 'Note'}: {n['content'][:600]}" for n in context["notes"]
        ))
    if context["documents"]:
        blocks = [
            f"[Source {i}] {d['filename']} — {d.get('location') or 'Document'}\n{d['content']}"
            for i, d in enumerate(context["documents"], start=1)
        ]
        parts.append("Passages from my documents:\n\n" + "\n\n".join(blocks))
    elif document_only:
        parts.append("No sufficiently relevant document passages were found.")
    if not parts:
        return ""
    return "<context>\n" + "\n\n".join(parts) + "\n</context>\n\n"


def trim_history(history: list[dict], budget_chars: int) -> list[dict]:
    """Keep the most recent turns that fit the remaining context budget."""
    kept, used = [], 0
    for item in reversed(history):
        size = len(item["content"])
        if used + size > budget_chars:
            break
        kept.append(item)
        used += size
    return list(reversed(kept))


def sse(payload: dict | str) -> str:
    if isinstance(payload, str):
        return f"data: {payload}\n\n"
    return "data: " + json.dumps(payload) + "\n\n"


# ============================================================
# Health & status
# ============================================================


@app.get("/api")
async def api_home():
    return {"name": "NEXUS AI", "status": "online", "message": "Your personal AI is ready."}


@app.get("/api/health")
async def health():
    settings = get_all_settings()
    alive = await llm.ollama_alive()
    return {
        "backend": "online",
        "ollama": "connected" if alive else "disconnected",
        "model": settings["active_model"],
        "embedding_model": EMBED_MODEL,
    }


@app.get("/api/status")
async def status():
    """Honest runtime state for the status indicator."""
    settings = get_all_settings()
    active = settings["active_model"]
    alive = await llm.ollama_alive()
    installed, loaded = [], []
    if alive:
        try:
            installed = await llm.list_models()
        except httpx.HTTPError:
            installed = []
        loaded = await llm.loaded_models()
    installed_names = {m["name"] for m in installed}
    loaded_names = {m["name"] for m in loaded}

    if not alive:
        ai_state = "unavailable"
    elif llm.STATE["loading_model"]:
        ai_state = "loading"
    elif active not in installed_names:
        ai_state = "model_missing"
    elif active in loaded_names:
        ai_state = "active"
    else:
        ai_state = "ready"

    network = await asyncio.to_thread(system_info.network_status, settings.get("network_probe", True))
    return {
        "backend": "online",
        "ollama": "connected" if alive else "disconnected",
        "ai_state": ai_state,
        "network": network,
        "active_model": active,
        "loading_model": llm.STATE["loading_model"],
        "loaded_models": loaded,
        "embedding_model": EMBED_MODEL,
        "embedding_ready": any(n.split(":")[0] == EMBED_MODEL.split(":")[0] for n in installed_names),
        "last_tokens_per_second": llm.STATE["last_tokens_per_second"],
        "quick_model": (await llm.model_for_mode("balanced", active)) if alive else None,
        "deep_model": (await llm.model_for_mode("deep", active)) if alive else None,
        "voice": voice_engine.status(),
        "tts": tts.status(),
        "cloud_services": [],  # NEXUS uses none. Listed so the UI can say so truthfully.
    }


def _lan_addresses() -> dict:
    """This Mac's address on the local network. No packets are sent."""
    import socket
    import subprocess

    ip = None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))  # UDP connect only picks a route
            ip = probe.getsockname()[0]
    except OSError:
        pass
    local_name = None
    try:
        name = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True, timeout=2).stdout.strip()
        local_name = f"{name}.local" if name else None
    except (OSError, subprocess.SubprocessError):
        pass
    return {"ip": ip if ip and not ip.startswith("127.") else None, "local_name": local_name}


def _require_this_mac(request: Request) -> None:
    host = request.client.host if request.client else ""
    if host not in LOOPBACK and host != "testclient":
        raise HTTPException(status_code=403, detail="Pairing is only available on the Mac itself.")


@app.get("/api/pairing")
async def pairing(request: Request):
    """Everything the iPhone needs to connect (only readable on this Mac)."""
    _require_this_mac(request)
    token = get_setting("lan_token")
    port = request.url.port or 8000
    addresses = await asyncio.to_thread(_lan_addresses)
    urls = []
    for host in (addresses["local_name"], addresses["ip"]):
        if host:
            urls.append(f"http://{host}:{port}/?token={token}")
    return {
        "lan_enabled": os.getenv("NEXUS_ALLOW_LAN") == "1",
        "urls": urls,
        "addresses": addresses,
        "port": port,
    }


@app.post("/api/pairing/reset")
async def reset_pairing(request: Request):
    """New pairing token: every phone that was connected has to pair again."""
    _require_this_mac(request)
    set_setting("lan_token", secrets.token_urlsafe(18))
    return {"success": True}


PROJECT_ROOT = Path(__file__).resolve().parent.parent
IPHONE_FLAG = PROJECT_ROOT / ".nexus" / "iphone"
ENGINE_SCRIPT = PROJECT_ROOT / "nexus-engine.sh"


class IPhoneAccess(BaseModel):
    enabled: bool


@app.get("/api/engine")
async def engine_info(request: Request):
    _require_this_mac(request)
    return {
        "iphone_access": IPHONE_FLAG.exists(),
        "lan_active": os.getenv("NEXUS_ALLOW_LAN") == "1",
        "can_restart": ENGINE_SCRIPT.exists(),
    }


@app.post("/api/engine/iphone")
async def set_iphone_access(body: IPhoneAccess, request: Request):
    """Turn iPhone access on/off, then restart Nexus in the background to apply it."""
    _require_this_mac(request)
    import subprocess

    IPHONE_FLAG.parent.mkdir(parents=True, exist_ok=True)
    if body.enabled:
        IPHONE_FLAG.touch()
    else:
        IPHONE_FLAG.unlink(missing_ok=True)
    if not ENGINE_SCRIPT.exists():
        raise HTTPException(status_code=500, detail="nexus-engine.sh is missing from the NEXUS folder.")
    # Detached so it survives this server being stopped; short delay lets this response finish.
    subprocess.Popen(
        ["/bin/bash", "-c", f"sleep 1; exec /bin/bash '{ENGINE_SCRIPT}' restart"],
        cwd=str(PROJECT_ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        env={k: v for k, v in os.environ.items() if k != "NEXUS_ALLOW_LAN"},
    )
    logger.info("iPhone access %s; restarting", "enabled" if body.enabled else "disabled")
    return {"restarting": True, "iphone_access": body.enabled}


@app.get("/api/client")
async def client_info(request: Request):
    host = request.client.host if request.client else ""
    return {"this_mac": host in LOOPBACK or host == "testclient"}


# ============================================================
# Models
# ============================================================


class ModelSelect(BaseModel):
    model: str


@app.get("/api/models")
async def models():
    try:
        installed = await llm.list_models()
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="Ollama is not running. Open the Ollama app.")
    loaded = {m["name"] for m in await llm.loaded_models()}
    active = get_setting("active_model")
    for m in installed:
        m["loaded"] = m["name"] in loaded
        m["active"] = m["name"] == active
    return {"models": [m for m in installed if not m["is_embedding"]], "embedding": [m for m in installed if m["is_embedding"]]}


@app.post("/api/models/active")
async def set_active_model(body: ModelSelect):
    names = {m["name"] for m in await llm.list_models()}
    if body.model not in names:
        raise HTTPException(status_code=404, detail="That model is not installed in Ollama.")
    previous = get_setting("active_model")
    set_setting("active_model", body.model)
    keep_alive = get_setting("keep_alive", "30m")
    if llm.is_hybrid(body.model):
        # One hybrid model covers Fast, Balanced and Thorough — drop old per-mode picks.
        set_setting("quick_model", "")
        set_setting("deep_model", "")

    async def swap():
        try:
            for loaded in await llm.loaded_models():  # free RAM on a 16 GB machine
                name = loaded["name"] or ""
                if name != body.model and "embed" not in name:
                    await llm.unload(name)
            await llm.warmup(body.model, keep_alive)
        except Exception as error:
            logger.warning("model swap failed: %s", error.__class__.__name__)

    asyncio.create_task(swap())
    return {"success": True, "active_model": body.model}


def _ram_gb() -> float:
    info = system_info.memory()
    return round((info.get("total") or 0) / 1024 ** 3) if info.get("available") else 16


@app.get("/api/models/recommended")
async def recommended_models():
    """Models picked from Hugging Face for Nexus, with what fits this Mac."""
    try:
        installed = [m["name"] for m in await llm.list_models()]
    except httpx.HTTPError:
        installed = []
    ram = _ram_gb()
    best = model_catalog.best_for(ram)
    active = get_setting("active_model")
    entries = []
    for entry in model_catalog.CATALOG:
        installed_as = next((n for n in installed if model_catalog.matches(entry, n)), None)
        entries.append({
            **entry,
            "installed_as": installed_as,
            "active": bool(installed_as and installed_as == active),
            "fits": entry["min_ram_gb"] <= ram,
            "best": entry["id"] == best["id"],
        })
    return {"ram_gb": ram, "models": entries}


class PullRequest(BaseModel):
    id: str


@app.post("/api/models/pull")
async def pull_model(body: PullRequest):
    """Download a recommended model into Ollama (needs internet once; then it's offline)."""
    entry = model_catalog.by_id(body.id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Unknown model.")

    async def generate():
        last_error = ""
        for source in entry["sources"]:
            try:
                yield sse({"status": f"Connecting for {source}", "source": source})
                async with llm.client().stream("POST", "/api/pull", json={"model": source},
                                               timeout=httpx.Timeout(connect=5.0, read=None, write=30.0, pool=10.0)) as response:
                    if response.status_code >= 400:
                        last_error = (await response.aread()).decode("utf-8", "replace")[:300]
                        continue
                    failed = False
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            event = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if event.get("error"):
                            last_error, failed = event["error"], True
                            break
                        progress = {"status": event.get("status", ""), "source": source}
                        if event.get("total") and event.get("completed") is not None:
                            progress["percent"] = round(event["completed"] / event["total"] * 100, 1)
                        yield sse(progress)
                    if failed:
                        continue
                yield sse({"done": True, "model": source})
                yield sse("[DONE]")
                return
            except httpx.ConnectError:
                yield sse({"error": "Ollama is not running. Open the Ollama app and try again."})
                yield sse("[DONE]")
                return
            except httpx.HTTPError as error:
                last_error = error.__class__.__name__
        offline = "connect" in last_error.lower() or "dial" in last_error.lower() or "lookup" in last_error.lower()
        yield sse({"error": "Downloading needs an internet connection. Connect once and try again."
                   if offline else f"Couldn't download {entry['name']}: {last_error or 'unknown error'}. "
                   "Updating Ollama (ollama.com/download) usually fixes this for new models."})
        yield sse("[DONE]")

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.post("/api/models/warmup")
async def warmup_model():
    model = get_setting("active_model")
    asyncio.create_task(llm.warmup(model, get_setting("keep_alive", "30m")))
    return {"success": True, "model": model}


# ============================================================
# Settings & profile
# ============================================================


class SettingsUpdate(BaseModel):
    mac_control: bool | None = None
    tts_voice: str | None = None
    tts_speed: float | None = None
    quick_model: str | None = None   # "" = automatic
    voice_model: str | None = None   # "" = automatic, "same" = the chat model
    deep_model: str | None = None    # "" = use the active model
    keep_alive: str | None = None
    allowed_folders: list[str] | None = None
    network_probe: bool | None = None
    use_memories: bool | None = None
    use_documents: bool | None = None
    warm_on_start: bool | None = None


@app.get("/api/settings")
async def read_settings():
    settings = get_all_settings()
    settings.pop("lan_token", None)
    settings["workspaces"] = WORKSPACES
    return settings


@app.put("/api/settings")
async def update_settings(body: SettingsUpdate):
    changes = body.model_dump(exclude_unset=True)
    if "allowed_folders" in changes:
        cleaned = []
        for folder in changes["allowed_folders"]:
            path = Path(os.path.expanduser(folder.strip())).resolve()
            if not path.is_dir():
                raise HTTPException(status_code=400, detail=f"Folder not found: {folder}")
            if str(path) in ("/", str(Path.home())):
                raise HTTPException(
                    status_code=400,
                    detail="Choose specific folders (e.g. ~/Documents/MBA), not the whole disk or home folder.",
                )
            cleaned.append(str(path))
        changes["allowed_folders"] = sorted(set(cleaned))
    for key in ("quick_model", "deep_model"):
        if changes.get(key):
            names = {m["name"] for m in await llm.list_models()}
            if changes[key] not in names:
                raise HTTPException(status_code=404, detail=f"{changes[key]} is not installed in Ollama.")
    if "tts_speed" in changes:
        changes["tts_speed"] = max(0.8, min(1.3, float(changes["tts_speed"])))
    if "tts_voice" in changes and changes["tts_voice"] not in {v["id"] for v in tts.available_voices()}:
        raise HTTPException(status_code=400, detail="Unknown voice.")
    if "keep_alive" in changes and changes["keep_alive"] not in ("5m", "15m", "30m", "1h", "4h", "-1"):
        raise HTTPException(status_code=400, detail="Unsupported keep-alive value.")
    for key, value in changes.items():
        set_setting(key, value)
    return await read_settings()


@app.get("/api/profile")
async def read_profile():
    return {"profile": get_profile()}


@app.put("/api/profile")
async def update_profile(body: dict):
    profile = get_profile()
    for key in profile:
        if key in body and isinstance(body[key], str):
            profile[key] = body[key].strip()[:2000]
    set_setting("profile", profile)
    return {"success": True, "profile": profile}


# ============================================================
# Conversations
# ============================================================


class ConversationCreate(BaseModel):
    title: str = "New conversation"
    workspace: str = "personal"


class ConversationUpdate(BaseModel):
    title: str | None = None
    pinned: bool | None = None
    workspace: str | None = None


def _ensure_conversation(conversation_id: str | None, workspace: str | None) -> tuple[str, bool]:
    with db() as connection:
        if conversation_id:
            row = connection.execute("SELECT id FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            if row:
                return conversation_id, False
        new_id = conversation_id or uuid.uuid4().hex
        now = now_iso()
        connection.execute(
            "INSERT INTO conversations (id, title, workspace, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (new_id, "New conversation", workspace or "personal", now, now),
        )
        return new_id, True


def _title_from(message: str) -> str:
    title = " ".join(message.strip().split())
    return (title[:57] + "…") if len(title) > 58 else title or "New conversation"


@app.get("/api/conversations")
async def list_conversations(q: str = "", limit: int = 50, workspace: str | None = None):
    sql = """
        SELECT c.*, COUNT(m.id) AS message_count,
               (SELECT content FROM messages WHERE conversation_id = c.id ORDER BY id DESC LIMIT 1) AS last_message
        FROM conversations c LEFT JOIN messages m ON m.conversation_id = c.id
    """
    params: list = []
    where = []
    if q.strip():
        where.append("(c.title LIKE ? OR c.id IN (SELECT conversation_id FROM messages WHERE content LIKE ?))")
        params += [f"%{q.strip()}%", f"%{q.strip()}%"]
    if workspace:
        where.append("c.workspace = ?")
        params.append(workspace)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " GROUP BY c.id ORDER BY c.pinned DESC, c.updated_at DESC LIMIT ?"
    params.append(max(1, min(limit, 200)))
    with db() as connection:
        rows = connection.execute(sql, params).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["last_message"] = (item.get("last_message") or "")[:140]
        item["pinned"] = bool(item["pinned"])
        result.append(item)
    return {"conversations": result}


@app.post("/api/conversations")
async def create_conversation(body: ConversationCreate):
    conversation_id, _ = _ensure_conversation(None, body.workspace)
    if body.title.strip() and body.title != "New conversation":
        with db() as connection:
            connection.execute("UPDATE conversations SET title = ? WHERE id = ?", (body.title.strip()[:120], conversation_id))
    return {"id": conversation_id}


@app.get("/api/conversations/{conversation_id}")
async def get_conversation(conversation_id: str):
    with db() as connection:
        conversation = connection.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        messages = connection.execute(
            "SELECT id, role, content, model, sources, created_at FROM messages WHERE conversation_id = ? ORDER BY id",
            (conversation_id,),
        ).fetchall()
    items = []
    for m in messages:
        item = dict(m)
        item["sources"] = json.loads(item["sources"]) if item["sources"] else []
        items.append(item)
    data = dict(conversation)
    data["pinned"] = bool(data["pinned"])
    return {"conversation": data, "messages": items}


@app.patch("/api/conversations/{conversation_id}")
async def update_conversation(conversation_id: str, body: ConversationUpdate):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="Nothing to update.")
    if "pinned" in changes:
        changes["pinned"] = int(bool(changes["pinned"]))
    if "title" in changes:
        changes["title"] = (changes["title"] or "").strip()[:120] or "New conversation"
    assignments = ", ".join(f"{k} = ?" for k in changes)
    with db() as connection:
        cursor = connection.execute(
            f"UPDATE conversations SET {assignments} WHERE id = ?", [*changes.values(), conversation_id]
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"success": True}


@app.delete("/api/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str):
    with db() as connection:
        connection.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation_id,))
        cursor = connection.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"success": True}


# ============================================================
# Chat — streaming, with memory + notes + document RAG
# ============================================================


# Small, quick models for spoken replies, best first. Spoken answers are one to
# three sentences, so a 4B model answers as well as the 9B — in about half the time.
VOICE_MODEL_CANDIDATES = ["qwen3.5:4b", "hf.co/unsloth/Qwen3.5-4B-GGUF:Q4_K_M", "qwen3:4b-instruct-2507-q4_K_M"]


async def _voice_model(settings: dict) -> str:
    chosen = settings.get("voice_model")
    try:
        installed = {m["name"] for m in await llm.list_models()}
    except httpx.HTTPError:
        installed = set()
    if chosen == "same":
        return await llm.model_for_mode("fast", settings["active_model"])
    if chosen and chosen in installed:
        return chosen
    for candidate in VOICE_MODEL_CANDIDATES:
        if candidate in installed:
            return candidate
    return await llm.model_for_mode("fast", settings["active_model"])


class ChatRequest(BaseModel):
    voice: bool = False          # spoken conversation: short, plain-text answers
    message: str
    history: list[dict] = Field(default_factory=list)  # v1 compatibility
    mode: Literal["fast", "balanced", "deep"] = "balanced"
    conversation_id: str | None = None
    model: str | None = None
    workspace: str | None = None
    use_memories: bool | None = None
    use_documents: bool | None = None


def _save_message(conversation_id: str, role: str, content: str, model: str | None = None, sources=None):
    with db() as connection:
        connection.execute(
            "INSERT INTO messages (conversation_id, role, content, model, sources, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (conversation_id, role, content, model, json.dumps(sources) if sources else None, now_iso()),
        )
        connection.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now_iso(), conversation_id))


def _load_history(conversation_id: str, limit: int = 24) -> list[dict]:
    with db() as connection:
        rows = connection.execute(
            "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT ?",
            (conversation_id, limit),
        ).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def _sanitise_history(history: list[dict]) -> list[dict]:
    return [
        {"role": h["role"], "content": h["content"]}
        for h in history
        if isinstance(h, dict) and h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str)
        and h["content"].strip()
    ]


@app.post("/api/chat")
async def chat(request: ChatRequest):
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    settings = get_all_settings()
    if request.model:
        model = request.model
    elif request.voice:
        model = await _voice_model(settings)
    else:
        model = await llm.model_for_mode(request.mode, settings["active_model"])
    keep_alive = settings.get("keep_alive", "30m")
    document_only = is_document_only_request(message)
    use_memories = settings.get("use_memories", True) if request.use_memories is None else request.use_memories
    use_documents = settings.get("use_documents", True) if request.use_documents is None else request.use_documents

    # Mac control: instant commands first, then the quick model picks a tool if phrasing is unusual.
    if settings.get("mac_control", True) and not document_only:
        started = datetime.now()
        plan = actions.route(message)
        planner = "instant"
        if plan is None and actions.looks_like_command(message):
            plan = await actions.plan_with_llm(message, await llm.model_for_mode("fast", settings["active_model"]))
            planner = "ai"
        if plan:
            return await _run_actions(plan, planner, started, message, request)

    conversation_id, created = _ensure_conversation(request.conversation_id, request.workspace)
    history = _sanitise_history(request.history) if created else _load_history(conversation_id)
    if created:
        with db() as connection:
            connection.execute("UPDATE conversations SET title = ? WHERE id = ?", (_title_from(message), conversation_id))
    _save_message(conversation_id, "user", message)

    small_talk = is_small_talk(message) and not document_only
    context = await retrieval.retrieve_context(
        message,
        use_memories=use_memories and not document_only and not small_talk,
        use_documents=(use_documents or document_only) and not small_talk,
        # A long-context model can read more passages per question.
        document_limit=4 if request.voice else (12 if llm.is_hybrid(model) else 8),
    )
    system_prompt = build_system_prompt(document_only, request.workspace, request.voice)
    context_block = build_context_block(context, document_only)
    final_message = f"{context_block}{message}" if context_block else message

    # ~3 characters per token, leave room for the reply.
    reply_reserve = min(llm.mode_settings(model, request.mode)["num_predict"], 3072) * 3
    budget = llm.context_for(model) * 3 - len(system_prompt) - len(final_message) - reply_reserve
    messages = [{"role": "system", "content": system_prompt}]
    if not document_only:
        messages += trim_history(history, max(budget, 1500))
    messages.append({"role": "user", "content": final_message})

    sources = [
        {"type": "document", "filename": d["filename"], "location": d.get("location") or "Document",
         "document_id": d.get("document_id"), "score": round(d["score"], 3)}
        for d in context["documents"]
    ] + [
        {"type": "memory", "label": m.get("label") or "General", "score": round(m["score"], 3)}
        for m in context["memories"]
    ] + [
        {"type": "note", "label": n.get("label") or "Note", "note_id": n.get("id"), "score": round(n["score"], 3)}
        for n in context["notes"]
    ]

    async def generate():
        reply: list[str] = []
        stats: dict = {}
        yield sse({"conversation_id": conversation_id, "model": model, "document_only": document_only})
        if context["error"]:
            yield sse({"notice": "Knowledge retrieval unavailable (embedding model not reachable). Answering without your documents and memories."})
        try:
            async for event in llm.stream_chat(model, messages, request.mode, keep_alive):
                if event["type"] == "reset":
                    reply.clear()
                    yield sse({"reset": True})
                elif event["type"] == "token":
                    reply.append(event["text"])
                    yield sse({"token": event["text"]})
                elif event["type"] == "status":
                    yield sse({"status": event["state"]})
                elif event["type"] == "done":
                    stats = event["stats"]
            if sources:
                yield sse({"sources": sources})
            yield sse({"stats": stats})
            yield sse("[DONE]")
        except httpx.ConnectError:
            yield sse({"error": "Ollama is not running. Open the Ollama app and try again."})
            yield sse("[DONE]")
        except Exception as error:
            logger.warning("chat error: %s", error.__class__.__name__)
            yield sse({"error": str(error)[:500]})
            yield sse("[DONE]")
        finally:
            text = "".join(reply).strip()
            if text:
                _save_message(conversation_id, "assistant", text, model, sources or None)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


async def _run_actions(plan: list[dict], planner: str, started: datetime, message: str, request: ChatRequest):
    conversation_id, created = _ensure_conversation(request.conversation_id, request.workspace)
    if created:
        with db() as connection:
            connection.execute("UPDATE conversations SET title = ? WHERE id = ?", (_title_from(message), conversation_id))
    _save_message(conversation_id, "user", message)
    results = await actions.execute(plan)
    reply = " ".join(r.get("say", "") for r in results).strip() or "Done."
    _save_message(conversation_id, "assistant", reply, f"actions:{planner}")
    elapsed = round((datetime.now() - started).total_seconds() * 1000)

    async def generate():
        yield sse({"conversation_id": conversation_id, "model": planner})
        yield sse({"actions": results})
        yield sse({"token": reply})
        yield sse({"stats": {"model": "Mac control" + (" (instant)" if planner == "instant" else " (AI)"), "total_ms": elapsed}})
        yield sse("[DONE]")

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


def stream_simple(prompt_messages: list[dict], mode: str = "balanced", extra: dict | None = None):
    """SSE stream for one-shot jobs (summaries etc.) in the same event format as chat."""
    settings = get_all_settings()

    async def generate():
        if extra:
            yield sse(extra)
        try:
            async for event in llm.stream_chat(settings["active_model"], prompt_messages, mode, settings.get("keep_alive", "30m")):
                if event["type"] == "reset":
                    yield sse({"reset": True})
                elif event["type"] == "token":
                    yield sse({"token": event["text"]})
                elif event["type"] == "status":
                    yield sse({"status": event["state"]})
                elif event["type"] == "done":
                    yield sse({"stats": event["stats"]})
        except httpx.ConnectError:
            yield sse({"error": "Ollama is not running. Open the Ollama app and try again."})
        except Exception as error:
            yield sse({"error": str(error)[:500]})
        yield sse("[DONE]")

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ============================================================
# Memory API (v1 contract preserved)
# ============================================================


class MemoryCreate(BaseModel):
    content: str
    category: str = "General"


class MemoryUpdate(BaseModel):
    content: str
    category: str = "General"


async def _try_embed(text: str) -> str | None:
    try:
        return json.dumps(await llm.embed(text))
    except Exception:
        return None  # saved anyway; embedded later by backfill


@app.get("/api/memories")
async def get_memories():
    with db() as connection:
        rows = connection.execute(
            "SELECT id, content, category, created_at, embedding IS NOT NULL AS indexed FROM memories ORDER BY created_at DESC"
        ).fetchall()
    return {"memories": [dict(r) for r in rows]}


@app.post("/api/memories")
async def save_memory(memory: MemoryCreate):
    content = memory.content.strip()
    category = memory.category.strip() or "General"
    if not content:
        raise HTTPException(status_code=400, detail="Memory content cannot be empty.")
    embedding = await _try_embed(content)
    with db() as connection:
        cursor = connection.execute(
            "INSERT INTO memories (content, category, created_at, embedding) VALUES (?, ?, ?, ?)",
            (content, category, now_iso(), embedding),
        )
        memory_id = cursor.lastrowid
    retrieval.invalidate("memories")
    return {"success": True, "message": "Memory saved successfully.", "id": memory_id, "indexed": embedding is not None}


@app.put("/api/memories/{memory_id}")
async def update_memory(memory_id: int, memory: MemoryUpdate):
    content = memory.content.strip()
    category = memory.category.strip() or "General"
    if not content:
        raise HTTPException(status_code=400, detail="Memory content cannot be empty.")
    embedding = await _try_embed(content)
    with db() as connection:
        cursor = connection.execute(
            "UPDATE memories SET content = ?, category = ?, embedding = ? WHERE id = ?",
            (content, category, embedding, memory_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Memory not found.")
    retrieval.invalidate("memories")
    return {"success": True, "message": "Memory updated successfully."}


@app.delete("/api/memories/{memory_id}")
async def delete_memory(memory_id: int):
    with db() as connection:
        cursor = connection.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Memory not found.")
    retrieval.invalidate("memories")
    return {"success": True, "message": "Memory deleted successfully."}


# ============================================================
# Documents (v1 contract preserved) + summarise + import from granted folders
# ============================================================


async def index_document(filename: str, file_bytes: bytes, workspace: str = "knowledge") -> dict:
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Supported formats: PDF, DOCX, XLSX, CSV, TXT and Markdown.")
    if not file_bytes:
        raise HTTPException(status_code=400, detail="The file is empty.")
    if len(file_bytes) > MAX_DOCUMENT_SIZE:
        raise HTTPException(status_code=413, detail="File exceeds the 20 MB limit.")

    sections = await asyncio.to_thread(extract_document_text, filename, file_bytes)
    if not sections:
        raise HTTPException(status_code=422, detail="No readable text found in document (scanned PDFs need OCR).")
    chunks = chunk_document(sections)
    if not chunks:
        raise HTTPException(status_code=422, detail="Document contains no usable text.")
    try:
        vectors = await llm.embed_many([retrieval.chunk_embed_text(filename, c["source_location"], c["content"]) for c in chunks])
    except httpx.ConnectError:
        raise HTTPException(status_code=503, detail="Ollama is not running, so the document can't be indexed yet.")
    except httpx.HTTPStatusError as error:
        raise HTTPException(status_code=503, detail=f"Embedding model '{EMBED_MODEL}' unavailable: {error.response.text[:200]}")

    stored_filename = f"{uuid.uuid4().hex}{extension}"
    file_path = DOCUMENTS_DIR / stored_filename
    file_path.write_bytes(file_bytes)
    try:
        with db() as connection:
            cursor = connection.execute(
                "INSERT INTO documents (filename, stored_filename, file_type, file_size, uploaded_at, workspace) VALUES (?, ?, ?, ?, ?, ?)",
                (filename, stored_filename, extension.lstrip("."), len(file_bytes), now_iso(), workspace),
            )
            document_id = cursor.lastrowid
            connection.executemany(
                "INSERT INTO document_chunks (document_id, chunk_index, content, source_location, embedding) VALUES (?, ?, ?, ?, ?)",
                [(document_id, c["chunk_index"], c["content"], c["source_location"], json.dumps(v)) for c, v in zip(chunks, vectors)],
            )
            new_rows = connection.execute(
                "SELECT id, content, source_location FROM document_chunks WHERE document_id = ?", (document_id,)
            ).fetchall()
            retrieval.fts_add(connection, [(r["id"], f"{filename} {r['source_location'] or ''} {r['content']}") for r in new_rows])
    except Exception:
        file_path.unlink(missing_ok=True)
        raise
    retrieval.invalidate("chunks")
    logger.info("document indexed type=%s chunks=%d", extension, len(chunks))
    return {
        "success": True,
        "message": "Document uploaded and indexed successfully.",
        "document_id": document_id,
        "filename": filename,
        "chunks_created": len(chunks),
    }


@app.post("/api/documents/upload", tags=["Documents"])
async def upload_document(file: UploadFile = File(...), workspace: str = "knowledge"):
    filename = Path(file.filename or "").name
    try:
        file_bytes = await file.read(MAX_DOCUMENT_SIZE + 1)
        return await index_document(filename, file_bytes, workspace)
    finally:
        await file.close()


@app.get("/api/documents", tags=["Documents"])
async def get_documents():
    with db() as connection:
        rows = connection.execute("""
            SELECT d.id, d.filename, d.file_type, d.file_size, d.uploaded_at, d.workspace,
                   COUNT(c.id) AS chunk_count
            FROM documents d LEFT JOIN document_chunks c ON d.id = c.document_id
            GROUP BY d.id ORDER BY d.uploaded_at DESC
        """).fetchall()
    return {"documents": [dict(r) for r in rows]}


@app.delete("/api/documents/{document_id}", tags=["Documents"])
async def delete_document(document_id: int):
    with db() as connection:
        document = connection.execute("SELECT stored_filename FROM documents WHERE id = ?", (document_id,)).fetchone()
        if document is None:
            raise HTTPException(status_code=404, detail="Document not found.")
        retrieval.fts_delete_document(connection, document_id)
        connection.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
        connection.execute("DELETE FROM documents WHERE id = ?", (document_id,))
        connection.execute("DELETE FROM document_notes WHERE document_id = ?", (document_id,))
    (DOCUMENTS_DIR / document["stored_filename"]).unlink(missing_ok=True)
    retrieval.invalidate("chunks")
    return {"success": True, "message": "Document deleted successfully."}


@app.post("/api/documents/{document_id}/summarize", tags=["Documents"])
async def summarize_document(document_id: int, style: Literal["brief", "detailed", "revision"] = "brief"):
    with db() as connection:
        doc = connection.execute("SELECT filename FROM documents WHERE id = ?", (document_id,)).fetchone()
        if doc is None:
            raise HTTPException(status_code=404, detail="Document not found.")
        chunks = connection.execute(
            "SELECT content, source_location FROM document_chunks WHERE document_id = ? ORDER BY chunk_index", (document_id,)
        ).fetchall()
    # Fit within the context window: sample evenly across the document.
    budget = llm.context_for(get_setting("active_model")) * 3 - 6000
    texts, used = [], 0
    step = max(1, int(sum(len(c["content"]) for c in chunks) / budget) + 1) if chunks else 1
    for c in chunks[::step]:
        if used + len(c["content"]) > budget:
            break
        texts.append(f"({c['source_location']}) {c['content']}")
        used += len(c["content"])
    instructions = {
        "brief": "Write a concise summary: a 2-sentence overview, then 5–8 key points as bullets.",
        "detailed": "Write a structured summary with headings for each major section, key arguments, data and conclusions.",
        "revision": "Create a revision sheet: key concepts with one-line definitions, important frameworks, likely exam questions, and a checklist of topics to revise.",
    }[style]
    coverage = "" if step == 1 else f"\nNote: the document is long; you are seeing an evenly spaced sample ({len(texts)} of {len(chunks)} passages). Say so briefly at the end."
    prompt = [
        {"role": "system", "content": "You summarise the user's own documents accurately. Never invent content." + coverage},
        {"role": "user", "content": f"{instructions}\n\nDocument: {doc['filename']}\n\n" + "\n\n".join(texts)},
    ]
    return stream_simple(prompt, "deep" if style != "brief" else "balanced", {"document": doc["filename"]})


class AnalyzeRequest(BaseModel):
    document_ids: list[int] = Field(default_factory=list)   # empty = all documents
    question: str = ""
    style: Literal["answer", "summary", "compare", "revision"] = "answer"


@app.post("/api/documents/analyze", tags=["Documents"])
async def analyze_documents(body: AnalyzeRequest):
    """Read many documents at once: per-document notes, then one combined, cited answer."""
    if body.style == "answer" and not body.question.strip():
        raise HTTPException(status_code=400, detail="Ask a question, or choose summarise, compare or revision sheet.")

    async def generate():
        try:
            async for event in multidoc.analyze(body.document_ids, body.question, body.style):
                yield sse(event)
        except httpx.ConnectError:
            yield sse({"error": "Ollama is not running. Open the Ollama app and try again."})
        except Exception as error:
            yield sse({"error": str(error)[:400]})
        yield sse("[DONE]")

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class FilePath(BaseModel):
    path: str
    workspace: str = "knowledge"


def _granted_path(raw: str) -> Path:
    allowed = files_access.normalise_folders(get_setting("allowed_folders", []))
    path = Path(os.path.expanduser(raw)).resolve()
    if not allowed or not files_access.is_within_allowed(path, allowed):
        raise HTTPException(status_code=403, detail="That file is outside the folders you have granted NEXUS access to.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    return path


@app.post("/api/documents/import", tags=["Documents"])
async def import_document(body: FilePath):
    path = _granted_path(body.path)
    if path.stat().st_size > MAX_DOCUMENT_SIZE:
        raise HTTPException(status_code=413, detail="File exceeds the 20 MB limit.")
    return await index_document(path.name, path.read_bytes(), body.workspace)


# ============================================================
# Files — read-only search inside explicitly granted folders
# ============================================================


@app.get("/api/files/search")
async def search_files(q: str = "", ext: str = "", sort: Literal["relevance", "recent"] = "relevance", limit: int = 30):
    folders = get_setting("allowed_folders", [])
    if not folders:
        return {"files": [], "granted": False}
    extensions = [e for e in ext.split(",") if e.strip()]
    files = await asyncio.to_thread(files_access.search, folders, q, extensions, sort, limit)
    return {"files": files, "granted": True, "folders": folders}


@app.post("/api/files/reveal")
async def reveal_file(body: FilePath):
    path = _granted_path(body.path)
    return {"success": await asyncio.to_thread(files_access.reveal_in_finder, str(path))}


@app.post("/api/files/open")
async def open_file(body: FilePath):
    path = _granted_path(body.path)
    return {"success": await asyncio.to_thread(files_access.open_file, str(path))}


@app.get("/api/files/downloads")
async def downloads_overview():
    allowed = files_access.normalise_folders(get_setting("allowed_folders", []))
    downloads = (Path.home() / "Downloads").resolve()
    if not files_access.is_within_allowed(downloads, allowed):
        raise HTTPException(status_code=403, detail="Grant NEXUS access to ~/Downloads in Settings first.")
    return await asyncio.to_thread(files_access.downloads_overview)


# ============================================================
# Notes & quick capture
# ============================================================


class NoteCreate(BaseModel):
    title: str = ""
    content: str = ""
    workspace: str = "personal"
    pinned: bool = False


class NoteUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    workspace: str | None = None
    pinned: bool | None = None


def _note_row(row) -> dict:
    item = dict(row)
    item.pop("embedding", None)
    item["pinned"] = bool(item["pinned"])
    return item


@app.get("/api/notes")
async def list_notes(q: str = "", workspace: str | None = None):
    sql, params, where = "SELECT * FROM notes", [], []
    if q.strip():
        where.append("(title LIKE ? OR content LIKE ?)")
        params += [f"%{q.strip()}%"] * 2
    if workspace:
        where.append("workspace = ?")
        params.append(workspace)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY pinned DESC, updated_at DESC LIMIT 500"
    with db() as connection:
        rows = connection.execute(sql, params).fetchall()
    return {"notes": [_note_row(r) for r in rows]}


@app.post("/api/notes")
async def create_note(body: NoteCreate):
    if body.workspace not in WORKSPACES:
        raise HTTPException(status_code=400, detail="Unknown workspace.")
    title = body.title.strip()[:200] or _title_from(body.content.split("\n")[0] if body.content else "Untitled note")
    embedding = await _try_embed(f"{title}\n{body.content}") if (body.content.strip() or title) else None
    now = now_iso()
    with db() as connection:
        cursor = connection.execute(
            "INSERT INTO notes (title, content, workspace, pinned, embedding, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (title, body.content, body.workspace, int(body.pinned), embedding, now, now),
        )
        row = connection.execute("SELECT * FROM notes WHERE id = ?", (cursor.lastrowid,)).fetchone()
    retrieval.invalidate("notes")
    return {"success": True, "note": _note_row(row)}


@app.put("/api/notes/{note_id}")
async def update_note(note_id: int, body: NoteUpdate):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="Nothing to update.")
    if "workspace" in changes and changes["workspace"] not in WORKSPACES:
        raise HTTPException(status_code=400, detail="Unknown workspace.")
    with db() as connection:
        existing = connection.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    if existing is None:
        raise HTTPException(status_code=404, detail="Note not found.")
    if "pinned" in changes:
        changes["pinned"] = int(bool(changes["pinned"]))
    if "title" in changes or "content" in changes:
        title = changes.get("title", existing["title"])
        content = changes.get("content", existing["content"])
        changes["embedding"] = await _try_embed(f"{title}\n{content}")
    changes["updated_at"] = now_iso()
    assignments = ", ".join(f"{k} = ?" for k in changes)
    with db() as connection:
        connection.execute(f"UPDATE notes SET {assignments} WHERE id = ?", [*changes.values(), note_id])
        row = connection.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    retrieval.invalidate("notes")
    return {"success": True, "note": _note_row(row)}


@app.delete("/api/notes/{note_id}")
async def delete_note(note_id: int):
    with db() as connection:
        cursor = connection.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Note not found.")
    retrieval.invalidate("notes")
    return {"success": True}


class Capture(BaseModel):
    text: str
    workspace: str | None = None


TASK_PREFIXES = ("todo", "to do", "task", "remind me to", "reminder", "need to", "must ")


@app.post("/api/capture")
async def quick_capture(body: Capture):
    """Deterministic, instant quick capture: tasks vs notes, with 'today/tomorrow' due dates."""
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Nothing to capture.")
    lowered = text.lower()
    if lowered.startswith(TASK_PREFIXES):
        title = text
        for prefix in sorted(TASK_PREFIXES, key=len, reverse=True):
            if lowered.startswith(prefix):
                title = text[len(prefix):].lstrip(" :-")
                break
        due = None
        today = datetime.now().date()
        for word, offset in ((" tomorrow", 1), (" today", 0), (" tonight", 0)):
            if title.lower().endswith(word):
                title = title[: -len(word)].rstrip(" ,")
                due = (today + timedelta(days=offset)).isoformat()
                break
        task = await create_task(TaskCreate(title=title[:200] or text[:200], due_date=due,
                                            workspace=body.workspace or "productivity"))
        return {"type": "task", **task}
    note = await create_note(NoteCreate(title="", content=text, workspace=body.workspace or "personal"))
    return {"type": "note", **note}


# ============================================================
# Unified search (command palette)
# ============================================================


@app.get("/api/search")
async def unified_search(q: str, limit: int = 6):
    term = f"%{q.strip()}%"
    if not q.strip():
        return {"conversations": [], "notes": [], "tasks": [], "documents": [], "memories": []}
    with db() as connection:
        conversations = connection.execute(
            "SELECT id, title, updated_at FROM conversations WHERE title LIKE ? OR id IN "
            "(SELECT conversation_id FROM messages WHERE content LIKE ?) ORDER BY updated_at DESC LIMIT ?",
            (term, term, limit),
        ).fetchall()
        notes = connection.execute(
            "SELECT id, title, substr(content, 1, 140) AS snippet, workspace FROM notes WHERE title LIKE ? OR content LIKE ? ORDER BY updated_at DESC LIMIT ?",
            (term, term, limit),
        ).fetchall()
        tasks = connection.execute(
            "SELECT id, title, status, due_date, priority FROM tasks WHERE title LIKE ? OR description LIKE ? ORDER BY updated_at DESC LIMIT ?",
            (term, term, limit),
        ).fetchall()
        documents = connection.execute(
            "SELECT DISTINCT d.id, d.filename, d.file_type FROM documents d LEFT JOIN document_chunks c ON c.document_id = d.id "
            "WHERE d.filename LIKE ? OR c.content LIKE ? LIMIT ?",
            (term, term, limit),
        ).fetchall()
        memories = connection.execute(
            "SELECT id, content, category FROM memories WHERE content LIKE ? LIMIT ?", (term, limit)
        ).fetchall()
    return {
        "conversations": [dict(r) for r in conversations],
        "notes": [dict(r) for r in notes],
        "tasks": [dict(r) for r in tasks],
        "documents": [dict(r) for r in documents],
        "memories": [dict(r) for r in memories],
    }


# ============================================================
# System & dashboard
# ============================================================


@app.get("/api/system")
async def system():
    info = await asyncio.to_thread(system_info.snapshot)
    info["suggestions"] = system_info.suggestions(info)
    return info


@app.get("/api/dashboard")
async def dashboard():
    today = datetime.now().date().isoformat()
    with db() as connection:
        priorities = connection.execute("""
            SELECT * FROM tasks WHERE status != 'completed' AND (due_date <= ? OR due_date IS NULL OR priority IN ('urgent','high'))
            ORDER BY CASE WHEN due_date < ? THEN 0 WHEN due_date = ? THEN 1 ELSE 2 END,
                     CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                     due_date ASC LIMIT 6
        """, (today, today, today)).fetchall()
        recent = connection.execute(
            "SELECT id, title, updated_at, workspace FROM conversations ORDER BY updated_at DESC LIMIT 5"
        ).fetchall()
        notes = connection.execute(
            "SELECT id, title, substr(content,1,160) AS snippet, workspace, updated_at FROM notes ORDER BY pinned DESC, updated_at DESC LIMIT 4"
        ).fetchall()
        counts = connection.execute("""
            SELECT (SELECT COUNT(*) FROM documents) AS documents,
                   (SELECT COUNT(*) FROM memories) AS memories,
                   (SELECT COUNT(*) FROM notes) AS notes,
                   (SELECT COUNT(*) FROM conversations) AS conversations,
                   (SELECT COUNT(*) FROM tasks WHERE status != 'completed') AS open_tasks,
                   (SELECT COUNT(*) FROM tasks WHERE status = 'completed' AND substr(completed_at,1,10) = ?) AS done_today,
                   (SELECT COUNT(*) FROM tasks WHERE status != 'completed' AND due_date < ?) AS overdue
        """, (today, today)).fetchone()
        workspace_rows = connection.execute("""
            SELECT workspace, SUM(n) AS items FROM (
                SELECT workspace, COUNT(*) AS n FROM notes GROUP BY workspace
                UNION ALL SELECT workspace, COUNT(*) FROM tasks WHERE status != 'completed' GROUP BY workspace
                UNION ALL SELECT workspace, COUNT(*) FROM conversations GROUP BY workspace
            ) GROUP BY workspace
        """).fetchall()
    profile = get_profile()
    return {
        "name": profile.get("preferred_name") or profile.get("name") or "",
        "priorities": [task_to_dict(r) for r in priorities],
        "recent_conversations": [dict(r) for r in recent],
        "recent_notes": [dict(r) for r in notes],
        "counts": dict(counts),
        "workspaces": {r["workspace"]: r["items"] for r in workspace_rows if r["workspace"]},
    }


# ============================================================
# Spotify (unchanged)
# ============================================================


@app.get("/api/automation/spotify/status")
async def get_spotify_status():
    return await asyncio.to_thread(spotify_status)


@app.post("/api/automation/spotify/play")
async def play_spotify():
    return await asyncio.to_thread(spotify_play)


@app.post("/api/automation/spotify/pause")
async def pause_spotify():
    return await asyncio.to_thread(spotify_pause)


@app.post("/api/automation/spotify/next")
async def next_spotify():
    return await asyncio.to_thread(spotify_next)


@app.post("/api/automation/spotify/previous")
async def previous_spotify():
    return await asyncio.to_thread(spotify_previous)


@app.post("/api/automation/spotify/volume")
async def set_spotify_volume(level: int):
    return await asyncio.to_thread(spotify_volume, level)


# ============================================================
# Mac control — confirmation for sensitive actions
# ============================================================


@app.get("/api/actions")
async def list_actions():
    return {"tools": [{"name": n, "description": t["description"], "tier": t["tier"]} for n, t in actions.TOOLS.items()],
            "enabled": get_setting("mac_control", True)}


@app.post("/api/actions/{action_id}/confirm")
async def confirm_action(action_id: str, request: Request):
    _require_this_mac(request)
    return await actions.confirm(action_id)


@app.post("/api/actions/{action_id}/cancel")
async def cancel_action(action_id: str):
    actions.cancel(action_id)
    return {"ok": True, "say": "Cancelled."}


# ============================================================
# Text-to-speech — Kokoro, one sentence at a time
# ============================================================


class SpeakRequest(BaseModel):
    text: str = Field(..., max_length=2000)
    voice: str | None = None
    speed: float | None = None


@app.get("/api/voice/voices")
async def voices():
    settings = get_all_settings()
    return {"voices": tts.available_voices(), "voice": settings.get("tts_voice", tts.DEFAULT_VOICE),
            "speed": settings.get("tts_speed", 1.05), "status": tts.status()}


@app.post("/api/voice/speak")
async def speak(body: SpeakRequest):
    if not tts.installed():
        raise HTTPException(status_code=503, detail="Kokoro voice isn't installed yet. Run setup_offline to add it.")
    settings = get_all_settings()
    voice = body.voice or settings.get("tts_voice", tts.DEFAULT_VOICE)
    speed = body.speed or settings.get("tts_speed", 1.05)
    try:
        audio = await asyncio.to_thread(tts.synthesize, body.text, voice, speed)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except Exception as error:
        logger.warning("tts failed: %s", error.__class__.__name__)
        raise HTTPException(status_code=500, detail=f"Voice failed: {error}")
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@app.post("/api/voice/warm")
async def voice_warm():
    """Called when voice mode opens: load the spoken-reply model and speech recogniser."""
    settings = get_all_settings()
    model = await _voice_model(settings)
    resident = {m["name"] for m in await llm.loaded_models()}
    async def load():
        try:
            await llm.warmup(model, settings.get("keep_alive", "30m"))
        except Exception as error:
            logger.info("voice model warmup skipped: %s", error.__class__.__name__)

    if model not in resident:
        asyncio.create_task(load())
    asyncio.create_task(asyncio.to_thread(voice_engine.warm))
    return {"model": model, "speech": voice_engine.status()}


@app.get("/api/voice/engine")
async def voice_engine_status():
    settings = get_all_settings()
    return {"speech": voice_engine.status(), "model": await _voice_model(settings),
            "tts": tts.status(), "candidates": VOICE_MODEL_CANDIDATES}


@app.post("/api/voice/upgrade")
async def voice_upgrade(request: Request):
    """
    One-time setup (needs internet): Parakeet speech recognition from Hugging Face,
    a small model for spoken replies, then a timed self-test with real speech.
    """
    _require_this_mac(request)
    import subprocess
    import sys
    import time as _time

    async def generate():
        yield sse({"step": "Installing Parakeet speech recognition (parakeet-mlx)…"})
        done = await asyncio.to_thread(subprocess.run, [sys.executable, "-m", "pip", "install", "--quiet",
                                       "--disable-pip-version-check", "parakeet-mlx"], capture_output=True, text=True)
        if done.returncode != 0:
            yield sse({"error": "pip couldn't install parakeet-mlx: " + (done.stderr or done.stdout)[-300:]})
            yield sse("[DONE]")
            return
        yield sse({"step": "Downloading the Parakeet model from Hugging Face (about 1.2 GB)…"})
        try:
            from huggingface_hub import snapshot_download

            await asyncio.to_thread(snapshot_download, voice_engine.PARAKEET_MODEL)
        except Exception as error:
            yield sse({"error": f"Couldn't download Parakeet: {error}"})
            yield sse("[DONE]")
            return

        installed = {m["name"] for m in await llm.list_models()}
        if not any(c in installed for c in VOICE_MODEL_CANDIDATES[:2]):
            for source in VOICE_MODEL_CANDIDATES[:2]:
                yield sse({"step": f"Downloading {source} for spoken replies (about 3 GB)…"})
                ok = False
                async with llm.client().stream("POST", "/api/pull", json={"model": source},
                                               timeout=httpx.Timeout(connect=5.0, read=None, write=30.0, pool=10.0)) as response:
                    async for line in response.aiter_lines():
                        try:
                            event = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if event.get("error"):
                            break
                        if event.get("total") and event.get("completed") is not None:
                            yield sse({"step": f"Downloading {source}", "percent": round(event["completed"] / event["total"] * 100, 1)})
                        if event.get("status") == "success":
                            ok = True
                if ok:
                    break

        # Self-test: speak a sentence with Kokoro, then time both recognisers on it.
        result = {"model": await _voice_model(get_all_settings())}
        if tts.installed():
            yield sse({"step": "Testing: speaking a sentence and transcribing it…"})
            sentence = "Hey Nexus, open YouTube and remind me to submit my sustainability report at five."
            wav = await asyncio.to_thread(tts.synthesize, sentence, "af_heart", 1.0)
            with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as handle:
                handle.write(wav)
                path = handle.name
            try:
                audio = voice_engine._read_wav(path)
                await asyncio.to_thread(voice_engine.parakeet_text, audio[:16000])  # load
                started = _time.perf_counter()
                text = await asyncio.to_thread(voice_engine.parakeet_text, audio)
                result["parakeet"] = {"text": text, "ms": round((_time.perf_counter() - started) * 1000)}
                if voice_engine._mlx_installed():
                    import mlx_whisper

                    ref = voice_engine._mlx_model_ref()
                    await asyncio.to_thread(mlx_whisper.transcribe, audio[:16000], path_or_hf_repo=ref, language="en", verbose=None)
                    started = _time.perf_counter()
                    whisper = await asyncio.to_thread(mlx_whisper.transcribe, audio, path_or_hf_repo=ref, language="en",
                                                      temperature=0.0, condition_on_previous_text=False, verbose=None)
                    result["whisper"] = {"text": whisper.get("text", "").strip(), "ms": round((_time.perf_counter() - started) * 1000)}
            except Exception as error:
                result["test_error"] = f"{error.__class__.__name__}: {error}"[:300]
            finally:
                os.remove(path)
        yield sse({"done": True, **result})
        yield sse("[DONE]")

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ============================================================
# Voice transcription — local Whisper, model cached between requests
# ============================================================

ALLOWED_AUDIO = {"audio/webm", "audio/mp4", "audio/mpeg", "audio/wav", "audio/ogg", "audio/x-wav", "audio/x-m4a"}


@app.post("/api/voice/transcribe", tags=["Voice"])
async def voice_transcribe(audio: UploadFile = File(...)):
    content_type = (audio.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_AUDIO:
        raise HTTPException(status_code=400, detail=f"Unsupported audio format: {content_type or 'unknown'}")
    audio_bytes = await audio.read(25 * 1024 * 1024 + 1)
    await audio.close()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audio file is empty.")
    if len(audio_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio file exceeds 25 MB.")

    suffix = Path(audio.filename or "recording.webm").suffix or ".webm"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
        temp_file.write(audio_bytes)
        temp_path = temp_file.name
    try:
        result = await asyncio.to_thread(voice_engine.transcribe, temp_path)
    finally:
        os.remove(temp_path)
    if not result.get("success"):
        raise HTTPException(status_code=503, detail=result.get("message", "Voice transcription failed."))
    return result


# ============================================================
# Tasks & productivity (v1 contract preserved, + workspace)
# ============================================================


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    status: Literal["todo", "in_progress", "completed"] = "todo"
    due_date: str | None = None
    workspace: str = "productivity"


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    status: Literal["todo", "in_progress", "completed"] | None = None
    due_date: str | None = None
    workspace: str | None = None


def task_to_dict(row):
    task = dict(row)
    today = datetime.now().date().isoformat()
    task["is_overdue"] = bool(task.get("due_date") and task["due_date"] < today and task["status"] != "completed")
    return task


def validate_due_date(value):
    if value in (None, ""):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="due_date must use YYYY-MM-DD format.")


TASK_ORDER = """
    ORDER BY CASE status WHEN 'in_progress' THEN 0 WHEN 'todo' THEN 1 ELSE 2 END,
             CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
             CASE WHEN due_date IS NULL THEN 1 ELSE 0 END, due_date ASC, created_at DESC
"""


@app.get("/api/tasks/summary", tags=["Tasks"])
async def get_task_summary():
    today = datetime.now().date().isoformat()
    with db() as connection:
        counts = connection.execute("""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN status != 'completed' THEN 1 ELSE 0 END) AS pending,
                   SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                   SUM(CASE WHEN status != 'completed' AND due_date IS NOT NULL AND due_date < ? THEN 1 ELSE 0 END) AS overdue,
                   SUM(CASE WHEN status != 'completed' AND due_date = ? THEN 1 ELSE 0 END) AS due_today
            FROM tasks
        """, (today, today)).fetchone()
        priority_rows = connection.execute(
            "SELECT priority, COUNT(*) AS count FROM tasks WHERE status != 'completed' GROUP BY priority"
        ).fetchall()
        upcoming_rows = connection.execute(
            "SELECT * FROM tasks WHERE status != 'completed' AND due_date IS NOT NULL AND due_date >= ? ORDER BY due_date ASC LIMIT 5",
            (today,),
        ).fetchall()
    return {
        "summary": {k: (counts[k] or 0) for k in ("total", "pending", "completed", "overdue", "due_today")},
        "pending_by_priority": {r["priority"]: r["count"] for r in priority_rows},
        "upcoming": [task_to_dict(r) for r in upcoming_rows],
    }


@app.get("/api/tasks/today", tags=["Tasks"])
async def get_today_tasks():
    today = datetime.now().date().isoformat()
    with db() as connection:
        rows = connection.execute("""
            SELECT * FROM tasks WHERE status != 'completed' AND (due_date = ? OR due_date IS NULL OR due_date < ?)
            ORDER BY CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                     CASE WHEN due_date IS NULL THEN 1 ELSE 0 END, due_date ASC
        """, (today, today)).fetchall()
    return {"date": today, "tasks": [task_to_dict(r) for r in rows]}


@app.get("/api/tasks", tags=["Tasks"])
async def get_tasks(status: str | None = None, priority: str | None = None, workspace: str | None = None):
    if status and status not in {"todo", "in_progress", "completed"}:
        raise HTTPException(status_code=400, detail="Invalid task status.")
    if priority and priority not in {"low", "medium", "high", "urgent"}:
        raise HTTPException(status_code=400, detail="Invalid task priority.")
    query, conditions, params = "SELECT * FROM tasks", [], []
    for column, value in (("status", status), ("priority", priority), ("workspace", workspace)):
        if value:
            conditions.append(f"{column} = ?")
            params.append(value)
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    with db() as connection:
        rows = connection.execute(query + TASK_ORDER, params).fetchall()
    return {"tasks": [task_to_dict(r) for r in rows]}


@app.post("/api/tasks", tags=["Tasks"])
async def create_task(task: TaskCreate):
    title = task.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Task title cannot be empty.")
    due_date = validate_due_date(task.due_date)
    now = now_iso()
    with db() as connection:
        cursor = connection.execute("""
            INSERT INTO tasks (title, description, priority, status, due_date, created_at, updated_at, completed_at, workspace)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (title, task.description.strip(), task.priority, task.status, due_date, now, now,
              now if task.status == "completed" else None, task.workspace))
        row = connection.execute("SELECT * FROM tasks WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return {"success": True, "task": task_to_dict(row)}


@app.put("/api/tasks/{task_id}", tags=["Tasks"])
async def update_task(task_id: int, updates: TaskUpdate):
    changes = updates.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="No task updates supplied.")
    with db() as connection:
        existing = connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Task not found.")
        values = {}
        for key, value in changes.items():
            if key == "title":
                value = value.strip()
                if not value:
                    raise HTTPException(status_code=400, detail="Task title cannot be empty.")
            elif key == "description":
                value = (value or "").strip()
            elif key == "due_date":
                value = validate_due_date(value)
            values[key] = value
        if "status" in values:
            values["completed_at"] = (existing["completed_at"] or now_iso()) if values["status"] == "completed" else None
        values["updated_at"] = now_iso()
        assignments = ", ".join(f"{column} = ?" for column in values)
        connection.execute(f"UPDATE tasks SET {assignments} WHERE id = ?", [*values.values(), task_id])
        row = connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return {"success": True, "task": task_to_dict(row)}


@app.delete("/api/tasks/{task_id}", tags=["Tasks"])
async def delete_task(task_id: int):
    with db() as connection:
        cursor = connection.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Task not found.")
    return {"success": True, "message": "Task deleted successfully."}


# ============================================================
# Serve the built interface (single local process, works offline)
# ============================================================

if FRONTEND_DIST.is_dir():
    from fastapi.staticfiles import StaticFiles

    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found.")
        candidate = (FRONTEND_DIST / full_path).resolve()
        if full_path and FRONTEND_DIST in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        # Never cache the page itself: after an update it must point at the new build.
        return FileResponse(FRONTEND_DIST / "index.html", headers={"Cache-Control": "no-cache"})
else:
    @app.get("/")
    async def home():
        return {"name": "NEXUS AI", "status": "online", "message": "Your personal AI is ready. Build the frontend (npm run build) to serve it from here."}
