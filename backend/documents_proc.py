"""Local text extraction and chunking for PDF, DOCX, XLSX, CSV, TXT and Markdown."""

from __future__ import annotations

import csv
import io
from pathlib import Path


def extract_pdf_text(file_bytes: bytes):
    import fitz  # PyMuPDF — imported lazily to keep startup fast

    pages = []
    with fitz.open(stream=file_bytes, filetype="pdf") as pdf:
        for page_number, page in enumerate(pdf, start=1):
            text = page.get_text("text").strip()
            if text:
                pages.append({"location": f"Page {page_number}", "text": text})
    return pages


def extract_docx_text(file_bytes: bytes):
    from docx import Document

    document = Document(io.BytesIO(file_bytes))
    sections = [p.text.strip() for p in document.paragraphs if p.text.strip()]
    for table_index, table in enumerate(document.tables, start=1):
        sections.append(f"Table {table_index}:")
        for row in table.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells)
            if row_text.strip(" |"):
                sections.append(row_text)
    text = "\n".join(sections)
    return [{"location": "Document", "text": text}] if text.strip() else []


def extract_xlsx_text(file_bytes: bytes):
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    sections = []
    try:
        for sheet in workbook.worksheets:
            rows = []
            for row in sheet.iter_rows(values_only=True):
                values = ["" if v is None else str(v) for v in row]
                if any(v.strip() for v in values):
                    rows.append(" | ".join(values))
            if rows:
                sections.append({"location": f"Sheet: {sheet.title}", "text": "\n".join(rows)})
    finally:
        workbook.close()
    return sections


def extract_csv_text(file_bytes: bytes):
    text = file_bytes.decode("utf-8-sig", errors="replace")
    rows = [" | ".join(r) for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    return [{"location": "CSV", "text": "\n".join(rows)}] if rows else []


def extract_plain_text(file_bytes: bytes, label: str = "Text file"):
    text = file_bytes.decode("utf-8-sig", errors="replace").strip()
    return [{"location": label, "text": text}] if text else []


def extract_document_text(filename: str, file_bytes: bytes):
    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        return extract_pdf_text(file_bytes)
    if extension == ".docx":
        return extract_docx_text(file_bytes)
    if extension == ".xlsx":
        return extract_xlsx_text(file_bytes)
    if extension == ".csv":
        return extract_csv_text(file_bytes)
    if extension == ".md":
        return extract_plain_text(file_bytes, "Markdown")
    if extension == ".txt":
        return extract_plain_text(file_bytes)
    raise ValueError("Unsupported document format.")


def chunk_document(sections, chunk_size: int = 1200, overlap: int = 200):
    """Fixed-size chunks that prefer to break on paragraph/sentence boundaries."""
    chunks = []
    chunk_index = 0
    for section in sections:
        text = section["text"].strip()
        location = section["location"]
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            if end < len(text):
                window = text[start:end]
                for separator in ("\n\n", "\n", ". ", " "):
                    cut = window.rfind(separator)
                    if cut > chunk_size * 0.6:
                        end = start + cut + len(separator)
                        break
            piece = text[start:end].strip()
            if piece:
                chunks.append({
                    "chunk_index": chunk_index,
                    "content": piece,
                    "source_location": location,
                })
                chunk_index += 1
            if end >= len(text):
                break
            start = max(end - overlap, start + 1)
    return chunks
