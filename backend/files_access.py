"""
Read-only file search inside folders the user has explicitly granted.

NEXUS never scans the whole Mac. Only paths under `allowed_folders`
(Settings → Data access) are searched, hidden folders and dependency
directories are skipped, and nothing is modified here.
"""

from __future__ import annotations

import os
import platform
import subprocess
import time
from pathlib import Path

SKIP_DIRS = {
    "node_modules", ".git", ".venv", "venv", "__pycache__", "Library",
    ".Trash", "build", "dist", ".next", "Pods", "DerivedData",
}
MAX_RESULTS = 60
MAX_FILES_SCANNED = 40_000


def normalise_folders(folders: list[str]) -> list[Path]:
    result = []
    for folder in folders or []:
        path = Path(os.path.expanduser(folder)).resolve()
        if path.is_dir():
            result.append(path)
    return result


def is_within_allowed(path: Path, allowed: list[Path]) -> bool:
    resolved = path.resolve()
    return any(resolved == root or root in resolved.parents for root in allowed)


def _walk(roots: list[Path]):
    scanned = 0
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS]
            for name in filenames:
                if name.startswith("."):
                    continue
                scanned += 1
                if scanned > MAX_FILES_SCANNED:
                    return
                yield Path(dirpath) / name


def search(folders: list[str], query: str = "", extensions: list[str] | None = None,
           sort: str = "relevance", limit: int = 30) -> list[dict]:
    roots = normalise_folders(folders)
    if not roots:
        return []
    terms = [t for t in query.lower().split() if t]
    exts = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in (extensions or [])}
    hits = []
    for path in _walk(roots):
        if exts and path.suffix.lower() not in exts:
            continue
        name = path.name.lower()
        if terms and not all(t in name or t in str(path.parent).lower() for t in terms):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        score = sum(3 if t in name else 1 for t in terms)
        hits.append({
            "path": str(path),
            "name": path.name,
            "folder": str(path.parent),
            "extension": path.suffix.lower().lstrip("."),
            "size": stat.st_size,
            "modified": stat.st_mtime,
            "score": score,
        })
        if len(hits) > 5000:
            break
    if sort == "recent" or not terms:
        hits.sort(key=lambda h: h["modified"], reverse=True)
    else:
        hits.sort(key=lambda h: (h["score"], h["modified"]), reverse=True)
    return hits[: min(limit, MAX_RESULTS)]


def reveal_in_finder(path: str) -> bool:
    """Show a file in Finder (non-destructive)."""
    if platform.system() != "Darwin":
        return False
    return subprocess.run(["open", "-R", path], timeout=5).returncode == 0


def open_file(path: str) -> bool:
    if platform.system() != "Darwin":
        return False
    return subprocess.run(["open", path], timeout=5).returncode == 0


def downloads_overview(limit: int = 15) -> dict:
    """Summary of ~/Downloads by type and age — used for 'organise downloads' suggestions."""
    downloads = Path.home() / "Downloads"
    if not downloads.is_dir():
        return {"exists": False}
    by_type: dict[str, dict] = {}
    old = []
    cutoff = time.time() - 90 * 86400
    for entry in downloads.iterdir():
        if entry.name.startswith(".") or not entry.is_file():
            continue
        try:
            stat = entry.stat()
        except OSError:
            continue
        ext = entry.suffix.lower().lstrip(".") or "other"
        bucket = by_type.setdefault(ext, {"count": 0, "bytes": 0})
        bucket["count"] += 1
        bucket["bytes"] += stat.st_size
        if stat.st_mtime < cutoff:
            old.append({"name": entry.name, "size": stat.st_size, "modified": stat.st_mtime})
    old.sort(key=lambda f: f["size"], reverse=True)
    return {"exists": True, "by_type": by_type, "older_than_90_days": old[:limit]}
