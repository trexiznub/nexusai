"""
NEXUS core: configuration, database access, schema migrations and settings.

Everything here is local. The database is a single SQLite file next to this
module; nothing is uploaded anywhere.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ------------------------------------------------------------------
# Paths & configuration
# ------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = Path(os.getenv("NEXUS_DB_PATH", BASE_DIR / "nexus_memory.db"))
DOCUMENTS_DIR = Path(os.getenv("NEXUS_DOCUMENTS_DIR", BASE_DIR / "documents"))
LOG_DIR = BASE_DIR / "logs"

DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

OLLAMA_URL = os.getenv("NEXUS_OLLAMA_URL", "http://127.0.0.1:11434")
DEFAULT_MODEL = os.getenv("NEXUS_MODEL", "qwen3:4b")
EMBED_MODEL = os.getenv("NEXUS_EMBED_MODEL", "nomic-embed-text")

MAX_DOCUMENT_SIZE = 20 * 1024 * 1024
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".txt", ".md", ".csv"}

# Workspaces. Stored on notes, conversations and tasks.
WORKSPACES = [
    "personal",
    "academics",
    "career",
    "finance",
    "projects",
    "productivity",
    "knowledge",
]

# ------------------------------------------------------------------
# Logging — never logs message content or personal data, only events.
# ------------------------------------------------------------------

logger = logging.getLogger("nexus")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(LOG_DIR / "nexus.log", encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    )
    logger.addHandler(handler)
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("NEXUS %(levelname)s: %(message)s"))
    logger.addHandler(console)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------
# Database
# ------------------------------------------------------------------


def get_db_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def db():
    """Connection that commits on success and always closes."""
    connection = get_db_connection()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}


def initialize_database() -> None:
    with db() as connection:
        # WAL gives concurrent reads while a write is in progress
        # (e.g. browsing memories while a document is being indexed).
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")

        # ---------------- existing tables (unchanged) ----------------
        connection.execute("""
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content TEXT NOT NULL,
                category TEXT DEFAULT 'General',
                created_at TEXT NOT NULL
            )
        """)
        if "embedding" not in _columns(connection, "memories"):
            connection.execute("ALTER TABLE memories ADD COLUMN embedding TEXT")

        connection.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                uploaded_at TEXT NOT NULL
            )
        """)
        if "workspace" not in _columns(connection, "documents"):
            connection.execute(
                "ALTER TABLE documents ADD COLUMN workspace TEXT DEFAULT 'knowledge'"
            )

        connection.execute("""
            CREATE TABLE IF NOT EXISTS document_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL,
                content TEXT NOT NULL,
                source_location TEXT,
                embedding TEXT,
                FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE
            )
        """)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_chunks_document ON document_chunks(document_id)"
        )

        connection.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT DEFAULT '',
                priority TEXT NOT NULL DEFAULT 'medium',
                status TEXT NOT NULL DEFAULT 'todo',
                due_date TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT
            )
        """)
        if "workspace" not in _columns(connection, "tasks"):
            connection.execute(
                "ALTER TABLE tasks ADD COLUMN workspace TEXT DEFAULT 'productivity'"
            )
        connection.execute("CREATE INDEX IF NOT EXISTS idx_tasks_due_date ON tasks(due_date)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)")

        # ---------------- new tables ----------------
        connection.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL DEFAULT 'New conversation',
                workspace TEXT DEFAULT 'personal',
                pinned INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                model TEXT,
                sources TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
            )
        """)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversations_updated ON conversations(updated_at)"
        )

        connection.execute("""
            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL DEFAULT '',
                workspace TEXT NOT NULL DEFAULT 'personal',
                pinned INTEGER NOT NULL DEFAULT 0,
                embedding TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_notes_updated ON notes(updated_at)"
        )

        connection.execute("""
            CREATE TABLE IF NOT EXISTS document_notes (
                document_id INTEGER NOT NULL,
                cache_key TEXT NOT NULL,
                notes TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (document_id, cache_key)
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)


# ------------------------------------------------------------------
# Settings & profile (stored in the database, never in source code)
# ------------------------------------------------------------------

DEFAULT_SETTINGS: dict[str, Any] = {
    "active_model": DEFAULT_MODEL,
    "keep_alive": "30m",
    "allowed_folders": [],          # explicit folders NEXUS may search
    "network_probe": True,          # show ONLINE/OFFLINE indicator
    "use_memories": True,
    "use_documents": True,
}

DEFAULT_PROFILE: dict[str, Any] = {
    "name": "",
    "preferred_name": "",
    "devices": "",
    "academic_background": "",
    "career_objectives": "",
    "active_projects": "",
    "preferences": "",
    "workflows": "",
    "about": "",
}


def get_setting(key: str, default: Any = None) -> Any:
    with db() as connection:
        row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    fallback = default if default is not None else DEFAULT_SETTINGS.get(key)
    if row is None:
        return fallback
    try:
        return json.loads(row["value"])
    except json.JSONDecodeError:
        return fallback


def set_setting(key: str, value: Any) -> None:
    with db() as connection:
        connection.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value)),
        )


def get_all_settings() -> dict[str, Any]:
    result = dict(DEFAULT_SETTINGS)
    with db() as connection:
        for row in connection.execute("SELECT key, value FROM settings WHERE key != 'profile'"):
            try:
                result[row["key"]] = json.loads(row["value"])
            except json.JSONDecodeError:
                pass
    return result


def get_profile() -> dict[str, Any]:
    stored = get_setting("profile", {}) or {}
    profile = dict(DEFAULT_PROFILE)
    profile.update({k: v for k, v in stored.items() if isinstance(v, str)})
    return profile


def profile_prompt_block(profile: dict[str, Any]) -> str:
    """Compact profile summary for the system prompt (empty fields skipped)."""
    labels = {
        "name": "Name",
        "preferred_name": "Preferred name",
        "devices": "Devices",
        "academic_background": "Academic background",
        "career_objectives": "Career objectives",
        "active_projects": "Active projects",
        "preferences": "Preferences",
        "workflows": "Workflows",
        "about": "About",
    }
    lines = []
    for key, label in labels.items():
        value = (profile.get(key) or "").strip()
        if value:
            # Keep the prompt small: long fields are clipped.
            lines.append(f"- {label}: {value[:400]}")
    return "\n".join(lines)
