"""OKF-inspired document passport (minimal, not full OKF conformance).

One archived document -> one ``document.md``: YAML frontmatter (typed,
stable ID, provenance, coverage) + compact body (summary, section/page/
sheet map, links). Values are grounded in already-extracted evidence
(``content.md`` + ``extraction.json`` + classifier suggestion); unknown
fields stay empty, never invented.

SQLite stays the operational source of truth; this file is a deterministic
projection written once at approval time (plus safe backfill for archives
created before this feature).
"""
from __future__ import annotations

import datetime as _dt
import json
import re

PASSPORT_VERSION = "0.1"
MAX_SUMMARY_CHARS = 1200
MAX_MAP_ENTRIES = 40
MAX_SNIPPET_CHARS = 800

_DATE_RES = [
    re.compile(r"\b(\d{2})[./-](\d{2})[./-](\d{4})\b"),
    re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"),
]
_DOCNUM_RE = re.compile(
    r"(?:договор|контракт|сч[её]т|акт|приказ|накладн\w*|соглашени\w*)[^.\n]{0,40}?№\s*([\w\-/\.]+)",
    re.IGNORECASE,
)
_INN_RE = re.compile(r"\bИНН\s*(\d{10,12})\b")


def _utcnow() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _yaml_scalar(value: str) -> str:
    """Quote a scalar so the frontmatter stays valid YAML (JSON-compatible)."""
    return json.dumps(value, ensure_ascii=False)


def _yaml_list(items: list[str]) -> str:
    if not items:
        return "[]"
    return "[" + ", ".join(json.dumps(i, ensure_ascii=False) for i in items) + "]"


def _first_text_lines(text: str, limit: int = 5) -> list[str]:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("<!--"):
            continue
        out.append(s)
        if len(out) >= limit:
            break
    return out


def extract_doc_facts(content_md: str) -> dict:
    """Grounded regex facts. Returns only strings found verbatim in text."""
    dates: list[str] = []
    for rx in _DATE_RES:
        for m in rx.finditer(content_md):
            dates.append(m.group(0))
            if len(dates) >= 8:
                break
    numbers: list[str] = []
    for m in _DOCNUM_RE.finditer(content_md):
        numbers.append(m.group(0).strip()[:120])
        if len(numbers) >= 8:
            break
    inns: list[str] = []
    for m in _INN_RE.finditer(content_md):
        inns.append(m.group(0).strip())
        if len(inns) >= 4:
            break
    return {"dates": dates, "doc_numbers": numbers, "inns": inns}


def build_content_map(content_md: str, extraction_data: dict,
                      original_name: str) -> list[str]:
    """Compact section/page/sheet map from evidence already present."""
    ext = original_name.lower()
    entries: list[str] = []
    if ext.endswith(".xlsx") or ext.endswith(".xls"):
        sheets = (extraction_data or {}).get("sheets") or []
        for s in sheets[:MAX_MAP_ENTRIES]:
            entries.append(f"Лист: {s} (см. content.md, раздел 'Лист: {s}')")
        return entries or ["табличные листы не распознаны — см. content.md"]
    if ext.endswith((".png", ".jpg", ".jpeg")):
        return ["одно изображение, OCR-текст целиком в content.md"]
    if ext.endswith((".doc", ".docx")):
        for line in content_md.splitlines():
            s = line.strip()
            if s.startswith("#") and len(entries) < MAX_MAP_ENTRIES:
                entries.append(s[:160])
        return entries or ["заголовков нет — сплошной текст в content.md"]
    # PDF (and fallback): per-page markers emitted by the extractor.
    pages = []
    for m in re.finditer(r"<!--\s*page\s+(\d+)(?:\s*\(OCR\))?\s*-->", content_md):
        pages.append(m.group(0))
    total = (extraction_data or {}).get("pages")
    if pages:
        out = []
        for i, marker in enumerate(pages[:MAX_MAP_ENTRIES], start=1):
            out.append(f"Стр. {i}: {marker} — фрагмент в content.md")
        if isinstance(total, int) and total > len(pages):
            out.append(f"… всего страниц в оригинале: {total}, "
                       f"текстовых маркеров: {len(pages)}")
        return out
    if isinstance(total, int) and total:
        return [f"PDF, страниц в оригинале: {total} (постраничные маркеры см. в content.md)"]
    return ["карта недоступна — см. content.md"]


def build_passport(doc: dict, content_md: str, extraction: dict,
                   rel_original: str, rel_content: str,
                   rel_document: str) -> str:
    """Render document.md text. Never raises on odd input (best effort)."""
    try:
        return _build(doc, content_md, extraction,
                      rel_original, rel_content, rel_document)
    except Exception as e:  # noqa: BLE001 - passport must not break archiving
        title = (doc.get("title") or doc.get("original_name") or "Документ")
        return (
            "---\n"
            f"type: {_yaml_scalar('document')}\n"
            f"title: {_yaml_scalar(str(title)[:200])}\n"
            f"passport_error: {_yaml_scalar(str(e)[:200])}\n"
            "---\n\nПаспорт построен частично: см. content.md и metadata.json.\n"
        )


def _build(doc: dict, content_md: str, extraction: dict,
           rel_original: str, rel_content: str, rel_document: str) -> str:
    suggestion = doc.get("suggestion") or {}
    title = doc.get("title") or suggestion.get("title") or doc.get("original_name", "")
    summary = doc.get("summary") or suggestion.get("summary") or ""
    summary = summary.strip()
    if not summary:
        snippet = " ".join(_first_text_lines(content_md, 3))
        summary = snippet[:MAX_SUMMARY_CHARS]
    facts = extract_doc_facts(content_md or "")
    data = (extraction or {}).get("data") or {}
    cmap = build_content_map(content_md or "", data,
                             doc.get("original_name", ""))
    engine = doc.get("engine", "") or (extraction or {}).get("engine", "")
    status = (extraction or {}).get("status", "") or doc.get("extraction_status", "")
    warnings = doc.get("warnings", []) or []
    keywords = suggestion.get("keywords", []) or []
    doc_type = suggestion.get("document_type", "") or ""
    created = _dt.datetime.fromtimestamp(
        doc.get("created_at", 0), tz=_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    fm = [
        "---",
        f"type: {_yaml_scalar('document')}",
        f"title: {_yaml_scalar(str(title)[:300])}",
        f"description: {_yaml_scalar(str(summary)[:500])}",
        f"category: {_yaml_scalar(str(doc.get('approved_category', '')))}",
        f"document_type: {_yaml_scalar(str(doc_type)[:120])}",
        f"tags: {_yaml_list([str(k)[:80] for k in keywords[:12]])}",
        f"doc_id: {_yaml_scalar(str(doc.get('id', '')))}",
        f"original: {_yaml_scalar(rel_original)}",
        f"original_name: {_yaml_scalar(str(doc.get('original_name', ''))[:200])}",
        f"original_sha256: {_yaml_scalar(str(doc.get('sha256', '')))}",
        f"original_bytes: {int(doc.get('size', 0) or 0)}",
        f"mime: {_yaml_scalar(str(doc.get('mime', '')))}",
        f"registered_at: {_yaml_scalar(created)}",
        f"passport_version: {_yaml_scalar(PASSPORT_VERSION)}",
        f"passport_generated_at: {_yaml_scalar(_utcnow())}",
        f"generated_by: {_yaml_scalar('archivist/passport-' + PASSPORT_VERSION)}",
        f"verified_by: {_yaml_scalar('human:reviewer')}",
        f"verify_note: {_yaml_scalar('папка подтверждена человеком; факты паспорта не верифицированы построчно')}",
        f"engine: {_yaml_scalar(str(engine)[:120])}",
        f"extraction_status: {_yaml_scalar(str(status)[:40])}",
        f"llm_provider: {_yaml_scalar(str(doc.get('llm_provider', ''))[:80])}",
        f"llm_model: {_yaml_scalar(str(doc.get('llm_model', ''))[:120])}",
        f"content: {_yaml_scalar(rel_content)}",
        f"self: {_yaml_scalar(rel_document)}",
        f"dates_found: {_yaml_list(facts['dates'][:8])}",
        f"doc_numbers_found: {_yaml_list(facts['doc_numbers'][:8])}",
        f"inns_found: {_yaml_list(facts['inns'][:4])}",
        f"coverage_warnings: {_yaml_list([str(w)[:160] for w in warnings[:8]])}",
        f"status: {_yaml_scalar('stable')}",
        "---",
    ]
    body = [
        "",
        f"# {title}",
        "",
        "## Краткое содержание",
        "",
        (summary or "—")[:MAX_SUMMARY_CHARS],
        "",
        "## Карта документа",
        "",
        *["- " + e for e in cmap],
        "",
        "## Источник и происхождение",
        "",
        f"- Оригинал: [{rel_original}]({rel_original}) "
        f"(SHA-256 `{doc.get('sha256', '')[:16]}…`, {doc.get('size', 0)} байт)",
        f"- Полное извлечённое содержимое: [{rel_content}]({rel_content})",
        f"- Движок извлечения: {engine or '—'}, статус: {status or '—'}",
        f"- Классификация: {doc_type or '—'}; предложение LLM "
        f"({doc.get('llm_provider', '') or 'ручной режим'}/{doc.get('llm_model', '') or '—'})",
        "",
        "## Покрытие и ограничения",
        "",
        ("- " + "\n- ".join(warnings[:8]) if warnings
         else "- Извлечение без предупреждений."),
        "- Паспорт — навигационная выжимка, а не полная копия: точные цитаты "
        "берите из content.md или оригинала с указанием страницы/листа/раздела.",
        "",
        "## Как цитировать",
        "",
        f"- ID документа: `{doc.get('id', '')}`",
        "- Формат ссылки: `<ID> / <файл> / <локатор>` — например "
        "`<ID> / content.md / стр. 2` или `<ID> / original.pdf / стр. 2`.",
        "",
    ]
    return "\n".join(fm + body)
