from __future__ import annotations
import re, shutil, uuid
from pathlib import Path
from typing import Any
import fitz
from docx import Document

def clean(text: str) -> str:
    text = text.replace("\x00", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()

def is_heading(text: str) -> bool:
    text = text.strip()
    return bool(text and len(text) <= 140 and len(text.split()) <= 18 and (
        re.match(r"^(chapter|section|part)\s+[\w.-]+", text, re.I)
        or re.match(r"^\d+(\.\d+)*\.?\s+\S", text)
        or (text.isupper() and len(text) >= 4)))

def section(ordinal: int, heading: str | None, content: str, start: int | None = None,
            end: int | None = None, kind: str = "text") -> dict[str, Any]:
    return {"ordinal": ordinal, "heading": heading, "content": clean(content),
            "page_start": start, "page_end": end, "element_type": kind}

def extract_pdf(path: Path) -> dict:
    sections, page_texts, ocr_pages, warnings = [], [], [], []
    current_heading, current, start, end = None, [], None, None
    def flush():
        nonlocal current, start, end
        value = "\n\n".join(current).strip()
        if value:
            sections.append(section(len(sections), current_heading, value, start, end))
        current, start, end = [], None, None
    with fitz.open(path) as pdf:
        pages = len(pdf)
        for number, page in enumerate(pdf, 1):
            blocks = []
            for block in page.get_text("dict").get("blocks", []):
                if block.get("type") != 0: continue
                lines = []
                for line in block.get("lines", []):
                    value = "".join(span.get("text", "") for span in line.get("spans", [])).strip()
                    if value: lines.append(value)
                value = clean("\n".join(lines))
                if value: blocks.append(value)
            page_text = "\n\n".join(blocks).strip()
            if len(page_text) < 35:
                try:
                    import pytesseract
                    from PIL import Image
                    if shutil.which("tesseract"):
                        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                        image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                        ocr = clean(pytesseract.image_to_string(image))
                        if len(ocr) > len(page_text):
                            page_text, blocks = ocr, [ocr]
                            ocr_pages.append(number)
                    else:
                        warnings.append("Tesseract not found on PATH; scanned pages may have no text.")
                except ImportError:
                    warnings.append("OCR dependencies unavailable; install Pillow and pytesseract.")
                except Exception as exc:
                    warnings.append(f"OCR failed on page {number}: {exc}")
            page_texts.append(page_text)
            for block in blocks:
                first = block.splitlines()[0].strip()
                if is_heading(first) and len(block) < 260:
                    flush(); current_heading = first
                    rest = "\n".join(block.splitlines()[1:]).strip()
                    if rest: current.append(rest); start = end = number
                else:
                    if start is None: start = number
                    end = number
                    current.append(block)
        flush()
    full = "\n\n".join(f"[Page {i}]\n{x}" for i, x in enumerate(page_texts, 1) if x)
    if not sections and full: sections = [section(0, None, full, 1, pages)]
    return {"sections": sections, "full_text": full, "page_count": pages,
            "ocr_pages": ocr_pages, "warnings": sorted(set(warnings)), "method": "pymupdf" + ("+tesseract" if ocr_pages else "")}

def extract_docx(path: Path) -> dict:
    doc = Document(path); sections = []; heading = None; parts = []
    def flush():
        nonlocal parts
        value = "\n\n".join(parts).strip()
        if value: sections.append(section(len(sections), heading, value))
        parts = []
    for para in doc.paragraphs:
        value = clean(para.text)
        if not value: continue
        style = (getattr(para.style, "name", "") or "").lower()
        if style.startswith("heading") or style == "title": flush(); heading = value
        else: parts.append(value)
    flush()
    for index, table in enumerate(doc.tables, 1):
        rows = [" | ".join(clean(cell.text) for cell in row.cells) for row in table.rows]
        if rows: sections.append(section(len(sections), f"Table {index}", "\n".join(rows), kind="table"))
    full = "\n\n".join(((s["heading"] + "\n") if s["heading"] else "") + s["content"] for s in sections)
    return {"sections": sections, "full_text": full, "page_count": None, "ocr_pages": [], "warnings": [], "method": "python-docx"}

def extract_txt(path: Path) -> dict:
    try: raw, encoding = path.read_text(encoding="utf-8-sig"), "utf-8"
    except UnicodeDecodeError: raw, encoding = path.read_text(encoding="cp1252"), "cp1252"
    sections, heading, parts = [], None, []
    def flush():
        nonlocal parts
        value = "\n".join(parts).strip()
        if value: sections.append(section(len(sections), heading, value))
        parts = []
    for line in raw.splitlines():
        if is_heading(line): flush(); heading = line.strip()
        else: parts.append(line)
    flush()
    full = "\n\n".join(((s["heading"] + "\n") if s["heading"] else "") + s["content"] for s in sections)
    return {"sections": sections, "full_text": full, "page_count": None, "ocr_pages": [], "warnings": [], "method": f"text:{encoding}"}

def extract_document(path: Path, ext: str) -> dict:
    if ext == ".pdf": return extract_pdf(path)
    if ext == ".docx": return extract_docx(path)
    if ext == ".txt": return extract_txt(path)
    raise ValueError("Unsupported file type")

def estimate_tokens(text: str) -> int:
    return max(1, len(re.findall(r"\w+|[^\w\s]", text)))

def split_long(text: str, limit: int, overlap: int) -> list[str]:
    remaining, result = text.strip(), []
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 2: cut = remaining.rfind(". ", 0, limit)
        if cut < limit // 2: cut = remaining.rfind(" ", 0, limit)
        if cut < limit // 2: cut = limit
        result.append(remaining[:cut].strip())
        remaining = remaining[max(1, cut - overlap):].strip()
    if remaining: result.append(remaining)
    return result

def make_chunks(sections: list[dict], limit: int = 1400, overlap: int = 180) -> list[dict]:
    output = []
    for si, sec in enumerate(sections):
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", sec["content"]) if p.strip()]
        current = ""
        for para in paragraphs:
            if len(para) > limit:
                if current: output.append((si, current)); current = ""
                output.extend((si, part) for part in split_long(para, limit, overlap))
            elif not current:
                current = para
            elif len(current) + len(para) + 2 <= limit:
                current += "\n\n" + para
            else:
                output.append((si, current))
                tail = current[-overlap:].strip()
                candidate = (tail + "\n\n" + para).strip() if tail else para
                current = candidate if len(candidate) <= limit else para
        if current: output.append((si, current))
    return [{"section_index": si, "chunk_index": i, "content": text,
             "token_estimate": estimate_tokens(text)} for i, (si, text) in enumerate(output)]
