# KnowledgeHub — Phase 1

A local-first document library built with React, TypeScript, FastAPI and SQLite.

## Features

- Upload multiple PDF, DOCX and TXT files
- Extract PDF text with page markers
- Extract DOCX paragraphs and tables
- Extract TXT text
- Store original files locally
- Store metadata and extracted text in SQLite
- Detect duplicate files using SHA-256
- List, preview extracted text and delete documents
- Dark responsive dashboard

## Requirements

- Windows 10/11
- Python 3.11 or 3.12 recommended
- Node.js 20 LTS or newer
- npm

## Start the backend

Double-click `start-backend.bat`, or run:

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

If PowerShell blocks activation, run this for the current terminal:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Backend:
- API: http://127.0.0.1:8000
- Swagger docs: http://127.0.0.1:8000/docs
- Health: http://127.0.0.1:8000/api/health

## Start the frontend

Open a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Frontend: http://127.0.0.1:5173

Or double-click `start-frontend.bat`.

## Test the backend

From the `backend` directory, with its virtual environment active:

```powershell
pip install pytest httpx
pytest -q
```

## Manual acceptance test

1. Start the backend and frontend.
2. Open http://127.0.0.1:5173.
3. Upload a text-based PDF, a DOCX and a TXT file.
4. Confirm each appears in Recent documents.
5. Open each filename and inspect extracted text.
6. Upload the same file again; it should be reported as a duplicate.
7. Search for a filename using the search field.
8. Delete a document and confirm it disappears.
9. Restart the backend and refresh the browser; remaining documents should still appear.

## Storage locations

- Original files: `storage/documents/`
- SQLite database: `data/knowledgehub.db`

Both directories are created automatically and excluded from Git.

## Current limitations

- Scanned PDFs are not OCR processed yet.
- PDF extraction is text-based; complex layouts, equations and images may not be represented perfectly.
- DOCX extraction includes paragraphs and tables, but not embedded images.
- Authentication and multi-user support are not included; this is a single-user local application.
- Upload size is limited to 50 MiB per file.
- AI, embeddings, collections, notes and quizzes are planned for later phases.

## Troubleshooting

### Frontend cannot connect
Check that the backend is running on port 8000 and that `/api/health` returns `{"status":"ok",...}`.

### `py` is not recognized
Install Python from https://www.python.org/downloads/windows/ and enable the Python launcher / PATH options.

### `npm` is not recognized
Install Node.js LTS from https://nodejs.org/ and reopen the terminal.

### PDF reports no extractable text
It may be scanned or image-only. OCR is planned for a later phase.

### Port already in use
Stop the process using port 8000 or 5173, or change the port in the relevant start command and frontend API configuration.
