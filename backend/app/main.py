from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import fitz
from docx import Document as DocxDocument
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.services.intelligence import extract_document as extract_structured_document, make_chunks

APP_DIR = Path(__file__).resolve().parent
PROJECT_DIR = APP_DIR.parent.parent
DATA_DIR = PROJECT_DIR / "data"
STORAGE_DIR = PROJECT_DIR / "storage" / "documents"
DB_PATH = DATA_DIR / "knowledgehub.db"

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MiB
CHUNK_READ_SIZE = 1024 * 1024

DATA_DIR.mkdir(parents=True, exist_ok=True)
STORAGE_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="KnowledgeHub API",
    description="Local-first personal knowledge management system",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                sha256 TEXT NOT NULL UNIQUE,
                uploaded_at TEXT NOT NULL,
                extracted_text TEXT NOT NULL,
                page_count INTEGER,
                processing_status TEXT NOT NULL DEFAULT 'ready'
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_uploaded_at "
            "ON documents(uploaded_at DESC)"
        )
        # Phase 2 migration: keep all Phase 1 documents and add intelligence metadata.
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(documents)").fetchall()}
        additions = {
            "extraction_method": "TEXT",
            "extraction_warnings": "TEXT NOT NULL DEFAULT '[]'",
            "extracted_at": "TEXT",
            "word_count": "INTEGER NOT NULL DEFAULT 0",
            "section_count": "INTEGER NOT NULL DEFAULT 0",
            "chunk_count": "INTEGER NOT NULL DEFAULT 0",
            "ocr_pages": "TEXT NOT NULL DEFAULT '[]'",
        }
        for column, sql_type in additions.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE documents ADD COLUMN {column} {sql_type}")
        conn.execute("""CREATE TABLE IF NOT EXISTS document_sections (
            id TEXT PRIMARY KEY, document_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
            heading TEXT, content TEXT NOT NULL, element_type TEXT NOT NULL DEFAULT 'text',
            page_start INTEGER, page_end INTEGER,
            FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE,
            UNIQUE(document_id, ordinal))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS document_chunks (
            id TEXT PRIMARY KEY, document_id TEXT NOT NULL, section_id TEXT,
            chunk_index INTEGER NOT NULL, content TEXT NOT NULL, page_start INTEGER,
            page_end INTEGER, token_estimate INTEGER NOT NULL,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE,
            FOREIGN KEY(section_id) REFERENCES document_sections(id) ON DELETE SET NULL,
            UNIQUE(document_id, chunk_index))""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sections_document ON document_sections(document_id, ordinal)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_document ON document_chunks(document_id, chunk_index)")


@app.on_event("startup")
def startup_event() -> None:
    init_db()


def extract_pdf(path: Path) -> tuple[str, int | None]:
    pages: list[str] = []
    with fitz.open(path) as pdf:
        page_count = len(pdf)
        for page_number, page in enumerate(pdf, start=1):
            text = page.get_text("text")
            if text.strip():
                pages.append(f"[Page {page_number}]\n{text.strip()}")
    return "\n\n".join(pages), page_count


def extract_docx(path: Path) -> tuple[str, int | None]:
    doc = DocxDocument(path)
    parts: list[str] = []
    for paragraph in doc.paragraphs:
        value = paragraph.text.strip()
        if value:
            parts.append(value)

    for table_index, table in enumerate(doc.tables, start=1):
        parts.append(f"[Table {table_index}]")
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))

    return "\n\n".join(parts), None


def extract_txt(path: Path) -> tuple[str, int | None]:
    # utf-8-sig handles ordinary UTF-8 and UTF-8 files with a BOM.
    try:
        return path.read_text(encoding="utf-8-sig"), None
    except UnicodeDecodeError:
        return path.read_text(encoding="cp1252"), None


def extract_document(path: Path, extension: str) -> tuple[str, int | None]:
    if extension == ".pdf":
        return extract_pdf(path)
    if extension == ".docx":
        return extract_docx(path)
    if extension == ".txt":
        return extract_txt(path)
    raise ValueError("Unsupported file type")


def serialize_document(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "filename": row["original_filename"],
        "file_type": row["file_type"],
        "file_size": row["file_size"],
        "sha256": row["sha256"],
        "uploaded_at": row["uploaded_at"],
        "page_count": row["page_count"],
        "processing_status": row["processing_status"],
        "text_length": len(row["extracted_text"]),
        "word_count": row["word_count"] if "word_count" in row.keys() else len(row["extracted_text"].split()),
        "section_count": row["section_count"] if "section_count" in row.keys() else 0,
        "chunk_count": row["chunk_count"] if "chunk_count" in row.keys() else 0,
        "extraction_method": row["extraction_method"] if "extraction_method" in row.keys() else None,
        "extraction_warnings": json.loads(row["extraction_warnings"] or "[]") if "extraction_warnings" in row.keys() else [],
        "ocr_pages": json.loads(row["ocr_pages"] or "[]") if "ocr_pages" in row.keys() else [],
    }


def persist_intelligence(document_id: str, result: dict) -> dict:
    sections = result["sections"]
    chunks = make_chunks(sections)
    section_ids = []
    with get_connection() as conn:
        conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
        conn.execute("DELETE FROM document_sections WHERE document_id = ?", (document_id,))
        for item in sections:
            section_id = str(uuid.uuid4())
            section_ids.append(section_id)
            conn.execute("""INSERT INTO document_sections
                (id, document_id, ordinal, heading, content, element_type, page_start, page_end)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (section_id, document_id, item["ordinal"], item["heading"], item["content"],
                 item["element_type"], item["page_start"], item["page_end"]))
        for item in chunks:
            section_id = section_ids[item["section_index"]]
            metadata = {"document_id": document_id, "section_index": item["section_index"],
                        "chunk_index": item["chunk_index"],
                        "page_start": sections[item["section_index"]]["page_start"],
                        "page_end": sections[item["section_index"]]["page_end"]}
            conn.execute("""INSERT INTO document_chunks
                (id, document_id, section_id, chunk_index, content, page_start, page_end,
                 token_estimate, metadata_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (str(uuid.uuid4()), document_id, section_id, item["chunk_index"], item["content"],
                 metadata["page_start"], metadata["page_end"], item["token_estimate"], json.dumps(metadata)))
        full_text = result["full_text"]
        conn.execute("""UPDATE documents SET extracted_text=?, page_count=?, processing_status='ready',
            extraction_method=?, extraction_warnings=?, extracted_at=?, word_count=?,
            section_count=?, chunk_count=?, ocr_pages=? WHERE id=?""",
            (full_text, result["page_count"], result["method"], json.dumps(result["warnings"]),
             datetime.now(timezone.utc).isoformat(), len(full_text.split()), len(sections),
             len(chunks), json.dumps(result["ocr_pages"]), document_id))
    return {"section_count": len(sections), "chunk_count": len(chunks),
            "word_count": len(result["full_text"].split()), "extraction_method": result["method"],
            "ocr_pages": result["ocr_pages"], "warnings": result["warnings"]}


@app.get("/api/documents/{document_id}/structure")
def get_document_structure(document_id: str):
    with get_connection() as conn:
        exists = conn.execute("SELECT id FROM documents WHERE id = ?", (document_id,)).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="Document not found")
        rows = conn.execute("SELECT id, ordinal, heading, content, element_type, page_start, page_end FROM document_sections WHERE document_id = ? ORDER BY ordinal", (document_id,)).fetchall()
    return {"document_id": document_id, "sections": [dict(row) for row in rows]}


@app.get("/api/documents/{document_id}/chunks")
def get_document_chunks(document_id: str, limit: int = 100, offset: int = 0):
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(status_code=400, detail="Invalid pagination values")
    with get_connection() as conn:
        exists = conn.execute("SELECT id FROM documents WHERE id = ?", (document_id,)).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="Document not found")
        total = conn.execute("SELECT COUNT(*) FROM document_chunks WHERE document_id = ?", (document_id,)).fetchone()[0]
        rows = conn.execute("SELECT id, chunk_index, content, page_start, page_end, token_estimate, metadata_json FROM document_chunks WHERE document_id = ? ORDER BY chunk_index LIMIT ? OFFSET ?", (document_id, limit, offset)).fetchall()
    return {"document_id": document_id, "total": total, "chunks": [
        {"id": row["id"], "chunk_index": row["chunk_index"], "content": row["content"],
         "page_start": row["page_start"], "page_end": row["page_end"],
         "token_estimate": row["token_estimate"], "metadata": json.loads(row["metadata_json"])}
        for row in rows]}


@app.post("/api/documents/{document_id}/process")
def reprocess_document(document_id: str):
    with get_connection() as conn:
        row = conn.execute("SELECT stored_filename, file_type FROM documents WHERE id = ?", (document_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Document not found")
        conn.execute("UPDATE documents SET processing_status = 'processing' WHERE id = ?", (document_id,))
    try:
        result = extract_structured_document(STORAGE_DIR / row["stored_filename"], "." + row["file_type"])
        if not result["full_text"].strip():
            raise ValueError("No text extracted. If this is a scanned PDF, install Tesseract OCR.")
        return persist_intelligence(document_id, result)
    except Exception as exc:
        with get_connection() as conn:
            conn.execute("UPDATE documents SET processing_status = 'failed' WHERE id = ?", (document_id,))
        raise HTTPException(status_code=422, detail=f"Processing failed: {exc}")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "KnowledgeHub API", "version": "0.2.0"}


@app.get("/api/documents")
def list_documents() -> dict:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY uploaded_at DESC"
        ).fetchall()
    return {"documents": [serialize_document(row) for row in rows]}


@app.get("/api/documents/{document_id}")
def get_document(document_id: str) -> dict:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ?", (document_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return serialize_document(row)


@app.get("/api/documents/{document_id}/content")
def get_document_content(document_id: str) -> dict:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT id, original_filename, extracted_text, page_count "
            "FROM documents WHERE id = ?",
            (document_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return {
        "id": row["id"],
        "filename": row["original_filename"],
        "content": row["extracted_text"],
        "page_count": row["page_count"],
    }


@app.post("/api/documents/upload")
async def upload_documents(files: list[UploadFile] = File(...)) -> JSONResponse:
    results = []
    errors = []

    for upload in files:
        original_name = Path(upload.filename or "unnamed").name
        extension = Path(original_name).suffix.lower()

        if extension not in ALLOWED_EXTENSIONS:
            errors.append({
                "filename": original_name,
                "error": "Unsupported file type. Allowed: PDF, DOCX, TXT.",
            })
            await upload.close()
            continue

        document_id = str(uuid.uuid4())
        stored_filename = f"{document_id}{extension}"
        destination = STORAGE_DIR / stored_filename
        digest = hashlib.sha256()
        total_size = 0

        try:
            with destination.open("wb") as output:
                while True:
                    chunk = await upload.read(CHUNK_READ_SIZE)
                    if not chunk:
                        break
                    total_size += len(chunk)
                    if total_size > MAX_FILE_SIZE:
                        raise ValueError("File exceeds the 50 MiB size limit.")
                    digest.update(chunk)
                    output.write(chunk)

            if total_size == 0:
                raise ValueError("The uploaded file is empty.")

            sha256 = digest.hexdigest()
            with get_connection() as conn:
                duplicate = conn.execute(
                    "SELECT id, original_filename FROM documents WHERE sha256 = ?",
                    (sha256,),
                ).fetchone()

            if duplicate:
                destination.unlink(missing_ok=True)
                results.append({
                    "filename": original_name,
                    "status": "duplicate",
                    "existing_document_id": duplicate["id"],
                    "message": f"Already uploaded as {duplicate['original_filename']}.",
                })
                continue

            structured_result = extract_structured_document(destination, extension)
            extracted_text = structured_result["full_text"]
            page_count = structured_result["page_count"]
            if not extracted_text.strip():
                raise ValueError(
                    "No text could be extracted. This may be a scanned PDF; OCR "
                    "support will be added in a later phase."
                )

            uploaded_at = datetime.now(timezone.utc).isoformat()
            with get_connection() as conn:
                conn.execute("""
                    INSERT INTO documents (
                        id, original_filename, stored_filename, file_type,
                        file_size, sha256, uploaded_at, extracted_text,
                        page_count, processing_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready')
                """, (
                    document_id, original_name, stored_filename, extension[1:],
                    total_size, sha256, uploaded_at, extracted_text, page_count,
                ))

            intelligence_summary = persist_intelligence(document_id, structured_result)
            results.append({
                "id": document_id,
                "filename": original_name,
                "status": "uploaded",
                "file_type": extension[1:],
                "file_size": total_size,
                "text_length": len(extracted_text),
                "page_count": page_count,
                **intelligence_summary,
            })

        except (ValueError, fitz.FileDataError, RuntimeError) as exc:
            destination.unlink(missing_ok=True)
            errors.append({"filename": original_name, "error": str(exc)})
        except Exception as exc:
            destination.unlink(missing_ok=True)
            errors.append({
                "filename": original_name,
                "error": f"Could not process file: {exc}",
            })
        finally:
            await upload.close()

    status_code = 200 if results else 400
    return JSONResponse(
        status_code=status_code,
        content={"results": results, "errors": errors},
    )


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: str) -> dict:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT stored_filename FROM documents WHERE id = ?",
            (document_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Document not found")
        conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))

    stored_path = STORAGE_DIR / row["stored_filename"]
    stored_path.unlink(missing_ok=True)
    return {"message": "Document deleted", "id": document_id}


@app.exception_handler(sqlite3.Error)
async def database_error_handler(request, exc):
    return JSONResponse(
        status_code=500,
        content={"detail": "A database error occurred."},
    )
