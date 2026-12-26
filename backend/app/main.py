from __future__ import annotations

import hashlib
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
    version="0.1.0",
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
    }


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "KnowledgeHub API", "version": "0.1.0"}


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

            extracted_text, page_count = extract_document(destination, extension)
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

            results.append({
                "id": document_id,
                "filename": original_name,
                "status": "uploaded",
                "file_type": extension[1:],
                "file_size": total_size,
                "text_length": len(extracted_text),
                "page_count": page_count,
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
