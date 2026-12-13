"""
Read many documents at once (map → reduce).

A 4B–8B local model cannot hold 15+ documents in its context window at the same
time, so Nexus works the way a careful researcher would:

  1. MAP    — for each document, pick the passages most relevant to the question
              (hybrid search inside that document) and ask the fast model for
              short, faithful notes with page/section references.
  2. REDUCE — combine all the notes into one answer that cites each document.

Notes are cached per (document, question, model) so asking again — or adding
one more document to the selection — only reads what's new.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import AsyncIterator

from . import llm, retrieval
from .core import db, get_all_settings, logger, now_iso

MAP_CONCURRENCY = 2          # matches OLLAMA_NUM_PARALLEL=2 set by the launcher
PASSAGES_PER_DOC = 6
CHARS_PER_DOC = 7000
NOTE_WORDS = 130
NOTHING = "NOTHING RELEVANT"

STYLE_GOALS = {
    "answer": "Answer the question using the notes.",
    "summary": "Write one combined summary: a short overview, then the key points grouped by theme.",
    "compare": "Compare and contrast the documents: where they agree, where they differ, and what each uniquely adds. Use a table if it helps.",
    "revision": "Create a revision sheet: key concepts with one-line definitions, frameworks, figures worth memorising, likely exam questions, and a checklist of topics.",
}
DEFAULT_QUESTIONS = {
    "summary": "What are the main points, arguments, data and conclusions?",
    "compare": "What does this document say about its main topics, and what positions or data does it give?",
    "revision": "Which concepts, definitions, frameworks and figures would a student need to revise?",
}


def _passages(document_id: int, question: str, vector) -> list[dict]:
    with db() as connection:
        total = connection.execute(
            "SELECT COUNT(*) FROM document_chunks WHERE document_id = ?", (document_id,)
        ).fetchone()[0]
        if total <= PASSAGES_PER_DOC:
            rows = connection.execute(
                "SELECT content, source_location AS location, chunk_index FROM document_chunks "
                "WHERE document_id = ? ORDER BY chunk_index", (document_id,)
            ).fetchall()
            return [dict(r) for r in rows]
    if vector is not None or question:
        hits = retrieval.search_chunks(
            question, vector, limit=PASSAGES_PER_DOC, per_document=PASSAGES_PER_DOC,
            document_ids=[document_id], gate=False,
        )
        if hits:
            return sorted(hits, key=lambda h: h["chunk_index"])
    # Fallback: evenly spaced passages across the document.
    with db() as connection:
        rows = connection.execute(
            "SELECT content, source_location AS location, chunk_index FROM document_chunks "
            "WHERE document_id = ? ORDER BY chunk_index", (document_id,)
        ).fetchall()
    step = max(1, len(rows) // PASSAGES_PER_DOC)
    return [dict(r) for r in rows[::step][:PASSAGES_PER_DOC]]


def _cache_key(document_id: int, question: str, model: str, chunks: int) -> str:
    raw = f"{document_id}|{chunks}|{model}|{question.strip().lower()}"
    return hashlib.sha1(raw.encode()).hexdigest()


async def _notes_for(doc: dict, question: str, vector, model: str, keep_alive: str) -> str:
    key = _cache_key(doc["id"], question, model, doc["chunk_count"])
    with db() as connection:
        cached = connection.execute(
            "SELECT notes FROM document_notes WHERE document_id = ? AND cache_key = ?", (doc["id"], key)
        ).fetchone()
    if cached:
        return cached["notes"]

    passages = _passages(doc["id"], question, vector)
    text, used = [], 0
    for p in passages:
        piece = f"({p.get('location') or 'Document'}) {p['content']}"
        if used + len(piece) > CHARS_PER_DOC:
            break
        text.append(piece)
        used += len(piece)

    messages = [
        {"role": "system", "content": (
            "You take notes from ONE of the user's documents for a research question. "
            f"Write at most {NOTE_WORDS} words as concise bullet points. Put the page or section in "
            "parentheses after each point, e.g. (Page 4). Only use what the passages say — never add "
            f"outside knowledge or guesses. If nothing in the passages is relevant, reply exactly: {NOTHING}"
        )},
        {"role": "user", "content": f"Question: {question}\nDocument: {doc['filename']}\n\nPassages:\n\n" + "\n\n".join(text)},
    ]
    notes = (await llm.complete(model, messages, keep_alive=keep_alive, mode="fast")).strip()
    with db() as connection:
        connection.execute(
            "INSERT OR REPLACE INTO document_notes (document_id, cache_key, notes, created_at) VALUES (?, ?, ?, ?)",
            (doc["id"], key, notes, now_iso()),
        )
    return notes


async def analyze(document_ids: list[int], question: str, style: str) -> AsyncIterator[dict]:
    settings = get_all_settings()
    keep_alive = settings.get("keep_alive", "30m")
    map_model = await llm.model_for_mode("fast", settings["active_model"])
    reduce_model = await llm.model_for_mode("balanced", settings["active_model"])

    with db() as connection:
        sql = """SELECT d.id, d.filename, COUNT(c.id) AS chunk_count FROM documents d
                 LEFT JOIN document_chunks c ON c.document_id = d.id"""
        params: list = []
        if document_ids:
            sql += f" WHERE d.id IN ({','.join('?' * len(document_ids))})"
            params = list(document_ids)
        sql += " GROUP BY d.id ORDER BY d.uploaded_at DESC LIMIT 80"
        docs = [dict(r) for r in connection.execute(sql, params).fetchall()]
    if not docs:
        raise ValueError("No documents selected.")

    research_question = question.strip() or DEFAULT_QUESTIONS.get(style, "What are the key points?")
    try:
        vector = await llm.embed(research_question, kind="query")
    except Exception:
        vector = None  # keyword search still narrows each document

    yield {"progress": {"done": 0, "total": len(docs), "phase": "reading", "model": map_model}}

    semaphore = asyncio.Semaphore(MAP_CONCURRENCY)
    results: dict[int, str] = {}

    async def worker(doc):
        async with semaphore:
            try:
                return doc, await _notes_for(doc, research_question, vector, map_model, keep_alive), None
            except Exception as error:
                return doc, "", str(error)

    done = 0
    for future in asyncio.as_completed([worker(d) for d in docs]):
        doc, notes, error = await future
        done += 1
        relevant = bool(notes) and NOTHING not in notes.upper()
        if relevant:
            results[doc["id"]] = notes
        if error:
            logger.warning("multidoc read failed: %s", error[:120])
        yield {"progress": {"done": done, "total": len(docs), "filename": doc["filename"], "relevant": relevant,
                            "error": bool(error), "phase": "reading"}}

    ordered = [d for d in docs if d["id"] in results]
    sources = [{"type": "document", "label": f"D{i}", "filename": d["filename"], "document_id": d["id"]}
               for i, d in enumerate(ordered, start=1)]
    if not ordered:
        yield {"token": "None of the selected documents contain anything relevant to that question."}
        return

    # Keep the combined notes inside the context window.
    budget = llm.context_for(reduce_model) * 3 - 9000
    per_doc = max(400, budget // len(ordered))
    notes_text = "\n\n".join(
        f"[D{i}] {d['filename']}\n{results[d['id']][:per_doc]}" for i, d in enumerate(ordered, start=1)
    )
    skipped = len(docs) - len(ordered)
    messages = [
        {"role": "system", "content": (
            "You combine research notes taken from several of the user's own documents into one answer. "
            "Cite documents inline as [D1], [D2] using the numbers given, and keep page references from the notes. "
            "Use only the notes — never invent facts. Point out disagreements between documents. Use Markdown."
        )},
        {"role": "user", "content": (
            f"{STYLE_GOALS.get(style, STYLE_GOALS['answer'])}\n\nQuestion: {research_question}\n\n"
            f"Notes from {len(ordered)} documents"
            + (f" ({skipped} other selected documents had nothing relevant)" if skipped else "")
            + f":\n\n{notes_text}"
        )},
    ]
    yield {"progress": {"done": len(docs), "total": len(docs), "phase": "writing", "model": reduce_model}}
    yield {"sources": sources}
    async for event in llm.stream_chat(reduce_model, messages, mode="deep", keep_alive=keep_alive):
        if event["type"] == "reset":
            yield {"reset": True}
        elif event["type"] == "token":
            yield {"token": event["text"]}
        elif event["type"] == "status":
            yield {"status": event["state"]}
        elif event["type"] == "done":
            yield {"stats": event["stats"]}
