"""
Local retrieval over memories, notes and document passages.

Documents use *hybrid* search:
  • semantic — cosine similarity against a cached, normalised embedding matrix
  • keyword  — SQLite FTS5 (BM25), which catches exact terms embeddings blur:
               acronyms (BRSR, CSRD), company names, figures, course codes
The two rankings are merged with reciprocal-rank fusion, gated so weak matches
are dropped, and diversified so several documents can contribute instead of
one long file taking every slot.

Memories and notes are short, so they use semantic search only.
"""

from __future__ import annotations

import json
import re
import threading

import numpy as np

from .core import db, logger
from . import llm

_SOURCES = {
    "memories": """
        SELECT id, content, category AS label, embedding FROM memories
        WHERE embedding IS NOT NULL
    """,
    "chunks": """
        SELECT dc.id, dc.content, d.filename || ' — ' || COALESCE(dc.source_location, 'Document') AS label,
               dc.embedding, d.filename AS filename, dc.source_location AS location,
               d.id AS document_id, dc.chunk_index
        FROM document_chunks dc JOIN documents d ON d.id = dc.document_id
        WHERE dc.embedding IS NOT NULL
    """,
    "notes": """
        SELECT id, title || char(10) || content AS content, title AS label, embedding, workspace
        FROM notes WHERE embedding IS NOT NULL
    """,
}

# Text that is embedded for a passage: the file name and location help the
# model match questions like "in my BRSR notes…".
CHUNK_EMBED_SQL = "d.filename || ' — ' || COALESCE(dc.source_location, '') || char(10) || dc.content"


def chunk_embed_text(filename: str, location: str | None, content: str) -> str:
    return f"{filename} — {location or ''}\n{content}"


class _Index:
    def __init__(self) -> None:
        self.matrix: np.ndarray | None = None
        self.rows: list[dict] = []
        self.position: dict[int, int] = {}
        self.dirty = True


_indexes = {name: _Index() for name in _SOURCES}
_lock = threading.Lock()


def invalidate(source: str | None = None) -> None:
    with _lock:
        for name, index in _indexes.items():
            if source is None or source == name:
                index.dirty = True


def _build(source: str) -> _Index:
    index = _indexes[source]
    if not index.dirty:
        return index
    with db() as connection:
        rows = connection.execute(_SOURCES[source]).fetchall()
    vectors, kept = [], []
    dim = None
    for row in rows:
        try:
            vector = json.loads(row["embedding"])
        except (TypeError, json.JSONDecodeError):
            continue
        if dim is None:
            dim = len(vector)
        if len(vector) != dim:
            continue  # embedding model changed; skip stale vectors
        vectors.append(vector)
        record = dict(row)
        record.pop("embedding", None)
        kept.append(record)
    if vectors:
        matrix = np.asarray(vectors, dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        index.matrix = matrix / norms
    else:
        index.matrix = None
    index.rows = kept
    index.position = {r["id"]: i for i, r in enumerate(kept)}
    index.dirty = False
    logger.info("retrieval index rebuilt source=%s items=%d", source, len(kept))
    return index


def _scores(index: _Index, query_vector: list[float]) -> np.ndarray | None:
    if index.matrix is None:
        return None
    query = np.asarray(query_vector, dtype=np.float32)
    if query.shape[0] != index.matrix.shape[1]:
        return None
    norm = np.linalg.norm(query)
    if norm == 0:
        return None
    return index.matrix @ (query / norm)


def search_vector(source: str, query_vector: list[float], limit: int = 5, threshold: float = 0.0) -> list[dict]:
    with _lock:
        index = _build(source)
        scores = _scores(index, query_vector)
        if scores is None:
            return []
        results = []
        for i in np.argsort(-scores)[: limit * 3]:
            score = float(scores[i])
            if score < threshold:
                break
            results.append({**index.rows[i], "score": score})
            if len(results) >= limit:
                break
        return results


# ------------------------------------------------------------------
# Keyword index (SQLite FTS5)
# ------------------------------------------------------------------

STOPWORDS = set("""
a an and are as at be by can could did do does for from had has have how i in is it its me my of on or our
please should so tell than that the their them then there these they this to was we were what when where which
who why will with would you your about give show find explain summarise summarize document documents notes
""".split())


def ensure_fts() -> bool:
    """Create and (if out of sync) rebuild the keyword index. Returns False if FTS5 is unavailable."""
    try:
        with db() as connection:
            connection.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(content, tokenize='porter unicode61')"
            )
            indexed = connection.execute("SELECT COUNT(*) FROM chunk_fts").fetchone()[0]
            total = connection.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0]
            if indexed != total:
                connection.execute("DELETE FROM chunk_fts")
                connection.execute(
                    "INSERT INTO chunk_fts (rowid, content) "
                    "SELECT dc.id, d.filename || ' ' || COALESCE(dc.source_location, '') || ' ' || dc.content "
                    "FROM document_chunks dc JOIN documents d ON d.id = dc.document_id"
                )
                logger.info("keyword index rebuilt chunks=%d", total)
        return True
    except Exception as error:  # SQLite without FTS5
        logger.warning("keyword search unavailable: %s", error)
        return False


def fts_add(connection, rows: list[tuple[int, str]]) -> None:
    try:
        connection.executemany("INSERT INTO chunk_fts (rowid, content) VALUES (?, ?)", rows)
    except Exception:
        pass


def fts_delete_document(connection, document_id: int) -> None:
    try:
        connection.execute(
            "DELETE FROM chunk_fts WHERE rowid IN (SELECT id FROM document_chunks WHERE document_id = ?)",
            (document_id,),
        )
    except Exception:
        pass


def _fts_query(text: str) -> str | None:
    terms = []
    for term in re.findall(r"[\w][\w&.-]*", text.lower()):
        term = term.strip(".-")
        if (len(term) > 1 or term.isdigit()) and term not in STOPWORDS and term not in terms:
            terms.append(term)
    if not terms:
        return None
    return " OR ".join(f'"{t}"' for t in terms[:16])


def _keyword_ranks(query: str, document_ids: list[int] | None, limit: int = 60) -> list[int]:
    match = _fts_query(query)
    if not match:
        return []
    sql = "SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH ?"
    params: list = [match]
    if document_ids:
        sql += f" AND rowid IN (SELECT id FROM document_chunks WHERE document_id IN ({','.join('?' * len(document_ids))}))"
        params += list(document_ids)
    sql += " ORDER BY rank LIMIT ?"
    params.append(limit)
    try:
        with db() as connection:
            return [r[0] for r in connection.execute(sql, params).fetchall()]
    except Exception:
        return []


# ------------------------------------------------------------------
# Hybrid passage search
# ------------------------------------------------------------------


def search_chunks(
    query: str,
    query_vector: list[float] | None,
    limit: int = 8,
    per_document: int = 2,
    document_ids: list[int] | None = None,
    min_semantic: float = 0.42,
    gate: bool = True,
) -> list[dict]:
    """Hybrid search with reciprocal-rank fusion and per-document diversity."""
    allowed = set(document_ids) if document_ids else None
    with _lock:
        index = _build("chunks")
        scores = _scores(index, query_vector) if query_vector is not None else None
        rows = index.rows
        position = index.position

    semantic: dict[int, float] = {}
    semantic_rank: list[int] = []
    if scores is not None:
        values = scores.tolist()
        semantic = {row["id"]: values[i] for i, row in enumerate(rows)}  # needed to gate keyword hits
        for i in np.argsort(-scores):
            row = rows[i]
            if allowed and row["document_id"] not in allowed:
                continue
            semantic_rank.append(row["id"])
            if len(semantic_rank) >= 60:
                break

    keyword_rank = [cid for cid in _keyword_ranks(query, document_ids) if cid in position]

    fused: dict[int, float] = {}
    for ranking in (semantic_rank, keyword_rank):
        for rank, cid in enumerate(ranking):
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (60 + rank)

    keyword_set = set(keyword_rank[:20])
    candidates = []
    for cid, fusion in sorted(fused.items(), key=lambda kv: kv[1], reverse=True):
        sem = semantic.get(cid, 0.0)
        if gate and not (sem >= min_semantic or (cid in keyword_set and sem >= min_semantic - 0.12)):
            continue
        candidates.append({**rows[position[cid]], "score": sem, "fusion": fusion, "keyword": cid in keyword_set})

    # Diversify: at most `per_document` passages per file on the first pass.
    picked, counts, overflow = [], {}, []
    for c in candidates:
        if counts.get(c["document_id"], 0) < per_document:
            picked.append(c)
            counts[c["document_id"]] = counts.get(c["document_id"], 0) + 1
        else:
            overflow.append(c)
        if len(picked) >= limit:
            break
    for c in overflow:
        if len(picked) >= limit:
            break
        picked.append(c)
    return picked


# ------------------------------------------------------------------
# Maintenance
# ------------------------------------------------------------------


async def backfill_missing_embeddings() -> int:
    """Embed memories/notes saved while the embedding model was unavailable."""
    updated = 0
    for table, text_sql in (("memories", "content"), ("notes", "title || char(10) || content")):
        with db() as connection:
            rows = connection.execute(
                f"SELECT id, {text_sql} AS text FROM {table} WHERE embedding IS NULL LIMIT 200"
            ).fetchall()
        if not rows:
            continue
        vectors = await llm.embed_many([r["text"] for r in rows])
        with db() as connection:
            connection.executemany(
                f"UPDATE {table} SET embedding = ? WHERE id = ?",
                [(json.dumps(v), r["id"]) for v, r in zip(vectors, rows)],
            )
        updated += len(rows)
        invalidate("memories" if table == "memories" else "notes")
    return updated


async def retrieve_context(query: str, use_memories: bool, use_documents: bool, document_limit: int = 8) -> dict:
    """One query embedding, reused for every source."""
    result = {"memories": [], "documents": [], "notes": [], "error": None}
    if not (use_memories or use_documents):
        return result
    try:
        vector = await llm.embed(query, kind="query")
    except Exception as error:  # embedding model missing or Ollama down
        result["error"] = str(error)
        vector = None
    if use_memories and vector is not None:
        result["memories"] = search_vector("memories", vector, limit=5, threshold=0.45)
        result["notes"] = search_vector("notes", vector, limit=3, threshold=0.5)
    if use_documents:
        # Keyword search still works if the embedding model is unavailable.
        result["documents"] = search_chunks(query, vector, limit=document_limit, gate=vector is not None)
        if vector is None:
            result["documents"] = [d for d in result["documents"] if d["keyword"]][:document_limit]
    return result


async def reembed_all_if_needed() -> int:
    """One-time migration to the current embedding scheme."""
    from .core import get_setting, set_setting

    if get_setting("embed_scheme") == llm.EMBED_SCHEME:
        return 0
    total = 0
    jobs = (
        ("SELECT dc.id, " + CHUNK_EMBED_SQL + " AS text FROM document_chunks dc JOIN documents d ON d.id = dc.document_id",
         "document_chunks", "chunks"),
        ("SELECT id, content AS text FROM memories", "memories", "memories"),
        ("SELECT id, title || char(10) || content AS text FROM notes", "notes", "notes"),
    )
    for select_sql, table, source in jobs:
        with db() as connection:
            rows = connection.execute(select_sql).fetchall()
        if not rows:
            continue
        vectors = await llm.embed_many([r["text"] for r in rows])
        with db() as connection:
            connection.executemany(
                f"UPDATE {table} SET embedding = ? WHERE id = ?",
                [(json.dumps(v), r["id"]) for v, r in zip(vectors, rows)],
            )
        invalidate(source)
        total += len(rows)
    set_setting("embed_scheme", llm.EMBED_SCHEME)
    logger.info("re-embedded %d items with scheme %s", total, llm.EMBED_SCHEME)
    return total
