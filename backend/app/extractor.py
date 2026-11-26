"""Document extraction behind a small `Extractor` interface.

v0.1 backends (real conversion, no stubs):
  PDF text  -> pypdf
  PDF scan  -> pdf2image + Tesseract (rus,eng)
  DOCX      -> python-docx (paragraphs + tables)
  XLSX      -> openpyxl (all sheets, values only)
  PNG/JPEG  -> Pillow + Tesseract
  DOC/XLS   -> LibreOffice headless conversion to DOCX/XLSX, then same path
               (source bytes are never modified)

A Docling backend can replace/augment these behind the same interface later.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

log = logging.getLogger("archivist.extractor")

ALLOWED_EXTS = {".docx", ".xlsx", ".pdf", ".png", ".jpg", ".jpeg", ".doc", ".xls"}
PDF_MIN_TEXT_CHARS_PER_PAGE = 300

MAGIC = {
    ".pdf": [b"%PDF"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".docx": [b"PK\x03\x04"],
    ".xlsx": [b"PK\x03\x04"],
    ".doc": [b"\xd0\xcf\x11\xe0"],
    ".xls": [b"\xd0\xcf\x11\xe0"],
}


@dataclass
class ExtractionResult:
    markdown: str
    data: dict
    warnings: list[str] = field(default_factory=list)
    status: str = "success"  # success | partial | failed
    engine: str = ""
    error: str = ""


def check_signature(path: str, ext: str) -> bool:
    sigs = MAGIC.get(ext, [])
    if not sigs:
        return False
    with open(path, "rb") as f:
        head = f.read(8)
    return any(head.startswith(s) for s in sigs)


def _docx_to_markdown(path: str) -> tuple[str, dict]:
    from docx import Document

    doc = Document(path)
    parts: list[str] = []
    tables = 0
    for p in doc.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        if p.style.name.startswith("Heading"):
            level = "".join(ch for ch in p.style.name if ch.isdigit()) or "1"
            parts.append(f"{'#' * min(int(level), 6)} {text}")
        else:
            parts.append(text)
    for t in doc.tables:
        tables += 1
        rows = [[c.text.strip() for c in row.cells] for row in t.rows]
        if not rows:
            continue
        parts.append("| " + " | ".join(rows[0]) + " |")
        parts.append("| " + " | ".join("---" for _ in rows[0]) + " |")
        for r in rows[1:]:
            parts.append("| " + " | ".join(r) + " |")
    return "\n\n".join(parts), {"paragraphs": len(doc.paragraphs), "tables": tables}


def _xlsx_to_markdown(path: str) -> tuple[str, dict]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    parts: list[str] = []
    sheets = []
    for ws in wb.worksheets:
        sheets.append(ws.title)
        parts.append(f"## Лист: {ws.title}")
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v) for v in row]
            if not any(c.strip() for c in cells):
                continue
            parts.append("| " + " | ".join(cells) + " |")
    return "\n\n".join(parts), {"sheets": sheets}


def _pdf_text(path: str) -> tuple[str, dict]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    page_texts = []
    for i, page in enumerate(reader.pages):
        try:
            t = page.extract_text() or ""
        except Exception as e:  # noqa: BLE001 - per-page best effort
            log.warning("pdf page %d extract failed: %s", i, e)
            t = ""
        page_texts.append(t.strip())
    return "\n\n".join(
        f"<!-- page {i} -->\n{text}"
        for i, text in enumerate(page_texts, start=1) if text
    ), {"pages": len(page_texts), "page_texts": page_texts}


def _ocr_image(image, langs: str) -> str:
    import pytesseract

    return pytesseract.image_to_string(image, lang=langs.replace(",", "+"))


def _pdf_ocr_pages(path: str, langs: str,
                   page_numbers: list[int]) -> dict[int, str]:
    from pdf2image import convert_from_path

    recognized: dict[int, str] = {}
    for page_number in page_numbers:
        images = convert_from_path(
            path, dpi=200, first_page=page_number, last_page=page_number)
        try:
            if len(images) != 1:
                raise RuntimeError("PDF renderer returned an incomplete page")
            recognized[page_number] = _ocr_image(images[0], langs).strip()
        finally:
            for image in images:
                image.close()
    return recognized


def _pdf_markdown(page_texts: list[str], ocr_texts: dict[int, str]) -> str:
    parts = []
    for page_number, page_text in enumerate(page_texts, start=1):
        ocr_text = ocr_texts.get(page_number)
        text = "\n".join(value for value in (page_text, ocr_text) if value)
        if text:
            ocr_marker = " (OCR)" if page_number in ocr_texts else ""
            parts.append(f"<!-- page {page_number}{ocr_marker} -->\n{text}")
    return "\n\n".join(parts)


def _image_to_markdown(path: str, langs: str) -> tuple[str, dict]:
    from PIL import Image

    with Image.open(path) as img:
        t = _ocr_image(img.convert("RGB"), langs).strip()
    return t, {"ocr": True}


def _legacy_convert(path: str, ext: str) -> str:
    """Convert DOC/XLS via LibreOffice headless. Returns converted file path."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise RuntimeError("legacy-конвертация недоступна: LibreOffice не установлен")
    outdir = tempfile.mkdtemp(prefix="lo-")
    target = "docx" if ext == ".doc" else "xlsx"
    proc = subprocess.run(
        [soffice, "--headless", "--convert-to", target, "--outdir", outdir, path],
        capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"LibreOffice не смог конвертировать файл: {proc.stderr[-500:]}")
    base = os.path.splitext(os.path.basename(path))[0] + "." + target
    converted = os.path.join(outdir, base)
    if not os.path.exists(converted):
        raise RuntimeError("LibreOffice не создал сконвертированный файл")
    return converted


class Extractor:
    def __init__(self, ocr_langs: str = "rus,eng"):
        self.ocr_langs = ocr_langs

    def extract(self, path: str, ext: str) -> ExtractionResult:
        ext = ext.lower()
        warnings: list[str] = []
        try:
            if ext in (".doc", ".xls"):
                converted = _legacy_convert(path, ext)
                try:
                    inner = self.extract(converted, ".docx" if ext == ".doc" else ".xlsx")
                finally:
                    shutil.rmtree(os.path.dirname(converted), ignore_errors=True)
                inner.warnings.insert(0, f"legacy {ext} сконвертирован через LibreOffice")
                inner.engine = f"libreoffice+{inner.engine}"
                return inner
            if ext == ".docx":
                md, data = _docx_to_markdown(path)
                engine = "python-docx"
            elif ext == ".xlsx":
                md, data = _xlsx_to_markdown(path)
                engine = "openpyxl"
            elif ext == ".pdf":
                md, data = _pdf_text(path)
                engine = "pypdf"
                page_texts = data.pop("page_texts")
                # A document-wide threshold misses scanned pages when short
                # registration marks make the overall text layer look usable.
                weak_pages = [
                    number for number, text in enumerate(page_texts, start=1)
                    if len(text) < PDF_MIN_TEXT_CHARS_PER_PAGE
                ]
                if weak_pages:
                    warnings.append(
                        "короткий текстовый слой на страницах "
                        + ", ".join(map(str, weak_pages))
                        + " — распознаю только эти страницы"
                    )
                    ocr_texts = {}
                    failed_pages = []
                    for page_number in weak_pages:
                        try:
                            ocr_texts.update(_pdf_ocr_pages(
                                path, self.ocr_langs, [page_number]))
                        except Exception as e:  # noqa: BLE001 - preserve other pages
                            failed_pages.append(page_number)
                            log.warning("pdf page %d OCR failed: %s", page_number, e)
                    md = _pdf_markdown(page_texts, ocr_texts)
                    data["ocr_pages"] = sorted(ocr_texts)
                    if failed_pages:
                        data["ocr_failed_pages"] = failed_pages
                        warnings.append(
                            "OCR не удался на страницах "
                            + ", ".join(map(str, failed_pages))
                            + "; сохранён доступный текст"
                        )
                    if ocr_texts:
                        engine = "pypdf+tesseract"
                        warnings.append("распознанные страницы OCR могут содержать ошибки")
                else:
                    data["ocr_pages"] = []
            elif ext in (".png", ".jpg", ".jpeg"):
                md, data = _image_to_markdown(path, self.ocr_langs)
                engine = "tesseract"
                warnings.append("изображение распознано через OCR, возможны ошибки")
            else:
                return ExtractionResult("", {}, ["неподдерживаемый формат"],
                                       "failed", "", f"unsupported extension {ext}")
        except Exception as e:  # noqa: BLE001 - convert to failed result
            log.exception("extraction failed for %s", path)
            return ExtractionResult("", {}, [], "failed", "", str(e)[:500])

        md = md.strip()
        if not md:
            return ExtractionResult("", data, warnings + ["извлечённый текст пуст"],
                                    "failed", engine, "empty extraction")
        if engine.endswith("tesseract") and len(md) < 20:
            return ExtractionResult(md, data, warnings + ["OCR дал почти пустой текст"],
                                    "failed", engine, "empty OCR result")
        status = "partial" if warnings else "success"
        return ExtractionResult(md, data, warnings, status, engine)
