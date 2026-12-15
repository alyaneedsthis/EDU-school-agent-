from __future__ import annotations

import re
from pathlib import Path

import pdfplumber
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.orm import Session

from models import Document, DocumentChunk

CHUNK_SIZE = 900
CHUNK_OVERLAP = 120


def extract_text(file_path: Path, original_name: str) -> tuple[str, int]:
    ext = Path(original_name).suffix.lower()
    if ext == ".pdf":
        return _extract_pdf(file_path)
    if ext in {".txt", ".md", ".markdown", ".csv"}:
        text_body = file_path.read_text(encoding="utf-8", errors="replace")
        return text_body, 1
    raise ValueError(f"Unsupported file type: {ext or 'unknown'}. Upload PDF, TXT, CSV, or Markdown.")


def _extract_pdf(file_path: Path) -> tuple[str, int]:
    pages: list[str] = []
    try:
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                tables = page.extract_tables() or []
                table_text = []
                for table in tables:
                    for row in table:
                        cells = [str(c).strip() if c is not None else "" for c in row]
                        if any(cells):
                            table_text.append(" | ".join(cells))
                body = page.extract_text() or ""
                combined = body
                if table_text:
                    combined = (body + "\n" + "\n".join(table_text)).strip()
                pages.append(combined)
            page_count = len(pdf.pages)
    except Exception:
        reader = PdfReader(str(file_path))
        pages = [(page.extract_text() or "") for page in reader.pages]
        page_count = len(reader.pages)

    text_body = "\n\n".join(p.strip() for p in pages if p and p.strip())
    return text_body, page_count


def chunk_text(text_body: str) -> list[str]:
    cleaned = re.sub(r"\n{3,}", "\n\n", text_body).strip()
    if not cleaned:
        return []
    words = cleaned.split()
    chunks: list[str] = []
    i = 0
    while i < len(words):
        piece = words[i : i + CHUNK_SIZE]
        chunks.append(" ".join(piece))
        i += CHUNK_SIZE - CHUNK_OVERLAP
    return chunks


def index_document(db: Session, document: Document, chunks: list[str]) -> None:
    db.query(DocumentChunk).filter(DocumentChunk.document_id == document.id).delete()
    db.execute(text("DELETE FROM document_fts WHERE document_id = :id"), {"id": document.id})

    for idx, chunk in enumerate(chunks):
        row = DocumentChunk(document_id=document.id, chunk_index=idx, chunk_text=chunk)
        db.add(row)
        db.flush()
        db.execute(
            text(
                """
                INSERT INTO document_fts (chunk_text, document_id, chunk_id, filename)
                VALUES (:chunk_text, :document_id, :chunk_id, :filename)
                """
            ),
            {
                "chunk_text": chunk,
                "document_id": document.id,
                "chunk_id": row.id,
                "filename": document.original_name,
            },
        )
    db.commit()


def search_documents(db: Session, query: str, limit: int = 8) -> list[dict]:
    q = query.strip()
    if not q:
        return []

    fts_query = " ".join(re.findall(r"[A-Za-z0-9]+", q))
    if not fts_query:
        return []

    try:
        rows = db.execute(
            text(
                """
                SELECT
                    document_fts.chunk_text,
                    document_fts.document_id,
                    document_fts.filename,
                    document_fts.chunk_id,
                    bm25(document_fts) AS rank
                FROM document_fts
                WHERE document_fts MATCH :q
                ORDER BY rank
                LIMIT :limit
                """
            ),
            {"q": fts_query, "limit": limit},
        ).mappings().all()
        return [dict(r) for r in rows]
    except Exception:
        like = f"%{q}%"
        chunks = (
            db.query(DocumentChunk)
            .filter(DocumentChunk.chunk_text.ilike(like))
            .limit(limit)
            .all()
        )
        results = []
        for chunk in chunks:
            results.append(
                {
                    "chunk_text": chunk.chunk_text,
                    "document_id": chunk.document_id,
                    "filename": chunk.document.original_name if chunk.document else "",
                    "chunk_id": chunk.id,
                    "rank": 0,
                }
            )
        return results


def curriculum_context(db: Session, topic: str, limit: int = 6) -> str:
    hits = search_documents(db, topic, limit=limit)
    if not hits:
        docs = db.query(Document).filter(Document.category == "curriculum").limit(3).all()
        parts = []
        for doc in docs:
            excerpt = (doc.extracted_text or "")[:2500]
            if excerpt:
                parts.append(f"[{doc.original_name}]\n{excerpt}")
        return "\n\n".join(parts)
    parts = []
    for hit in hits:
        excerpt = hit["chunk_text"][:1800]
        parts.append(f"[{hit['filename']}]\n{excerpt}")
    return "\n\n".join(parts)
