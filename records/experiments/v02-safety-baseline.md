# v0.2 safety checkpoint + synthetic baseline (issue #1)

Date: 2026-11-25. Scope: test isolation, synthetic baseline of the ACTUAL
v0.1 Extractor, upstream verification of the three named candidates.
No real documents, no external API calls, no downloads, no integration.

## 1. Host and resources (measured)

- CPU: 16 threads (cap used: `OMP_THREAD_LIMIT=4`, one document at a time).
- RAM: 15 GB total, ~4.2 GB available; swap 15 GB, ~9.7 GB already used
  → host under memory pressure; heavy downloads/extra models avoided.
- Disk: 101 GB free on `/`.
- Tesseract language data (`rus+eng`): 18 MB.
- Ollama: **0.11.4** (relevant: Tev1 needs ≥0.35, see §4).
- Live stack untouched: `ai-archivist-app-1` + `ai-archivist-worker-1`
  on volume `ai-archivist_aiarch-data`, port 8080.

## 2. Test isolation (proven, in `scripts/smoke.sh`)

- Default run uses project `aiarch-test`, volume `aiarch-test_aiarch-data`,
  port 18080. Script refuses `TEST_PROJECT=ai-archivist` / `TEST_PORT=8080`
  and aborts if the test container would mount the live volume
  (name check before up + `docker inspect` mount check after up).
- Live fingerprint = `sha256sum` list of `/live/archive` + `/live/inbox`
  (`/live/state` excluded: heartbeat/WAL churn), taken BEFORE and AFTER.
- Result (two full runs, incl. restart-persistence): hash lists identical
  (14 files), `SMOKE PASS`. Cleanup `down -v` removes only the test volume
  (verified: `aiarch-test_aiarch-data Removed`, live containers still up).
- Uploads: fixtures only (`contract.docx`, `act_scan.png` + legacy
  `contract.doc`, `spec.xls` checked separately, see §3).

## 3. Synthetic baseline — ACTUAL Extractor (no Docling)

`scripts/bench_baseline.py`, 1 cold + 2 warm runs/doc, same machine.
Full JSON: `bench_baseline_2026-11-25.json`. Medians (run 2; run 1 in
parentheses — host load causes variance, no extrapolation):

| file | median s | status | controls |
|---|---|---|---|
| contract.docx | 0.022 (0.022) | success | Насос НМ-100 / 150000 / Клапан КД-50 — OK |
| spec.xlsx | 0.007 (0.007) | success | Насос НМ-100 / Спецификация / 30 дней — OK |
| contract_text.pdf | 0.007 (0.004) | success | Насос НМ-100 / поставка оборудования — OK |
| act_scan.png | 0.680 (0.352) | partial (OCR warning, honest) | Акт выполненных работ / Насос НМ-100 — OK |
| act_scan.pdf | 2.317 (1.615) | partial (OCR warning, honest) | same — OK |
| act_scan.jpg (runtime-generated from PNG, q90) | 0.559 (0.604) | partial, controls OK | JPEG path works |

- Maximum of the separate process and child RSS high-water marks: 115.5 MB. This does not measure their combined peak; total peak RAM is unknown. No OOM/swap incident
  from the experiment itself.
- Legacy DOC/XLS (in isolated container, LibreOffice headless):
  `contract.doc → awaiting_review/success (libreoffice+python-docx)`,
  `spec.xls → awaiting_review/success (libreoffice+openpyxl)`, RU content
  intact. Local venv run cannot do DOC/XLS (no soffice) — docker covers it.
- SHA-256 dedup proven on test instance: re-upload of `contract.doc`
  rejected as duplicate.

## 4. Candidate verification (upstream only, nothing downloaded)

| candidate | version pinned | CPU / size | Cyrillic | license (integration gate) | verdict |
|---|---|---|---|---|---|
| Indra (`datalab-to/indra`, `indra-ocr==1.2.0`, PyPI) | 1.2.0 (2026-11-24) | ONNX, no torch, ~114 MB | yes (`rec.onnx` covers Cyrillic; 95 langs measured) | code Apache-2.0, **weights Modified OpenRAIL-M** (free only research/personal/startups <$5M, no competitive use) | **REJECT** for default image — commercial-use/redistribution compatibility not established |
| LiteParse + OCRia-nano-1 (`run-llama/liteparse`, HF `llamaindex/OCRia-nano-1`) | report Nov 2026 | 8.1M params, 60–75 MB, 426 ms/page/core, ParseBench-2 59.2 vs Tesseract 48.7 | **unconfirmed** (per-line script router; Cyrillic not explicitly listed) | parser Apache-2.0, **weights OCRia-nano-1 Model License (Open RAIL-M based)**: free <$2M revenue+funding; competing doc-parsing/OCR use needs a license at any size | **REJECT** for default image — license + unconfirmed Cyrillic |
| Tev1-0.8B (Together AI, Ollama `tev1:0.8b`) | Ollama library entry, ~1 month old | 812 MB download, `/v1/systemone` decision API | training/eval English-focused ("other languages not tested"), ~2k ctx, 64 KiB cap | fine-tune weights license **"being finalized"** (unclear) | **BLOCKED** — host Ollama 0.11.4 < required 0.35; license unclear; poor fit for RU full-text classification |

Second candidate not attempted: first already fails the license gate and
the host is swap-pressured. **KEEP existing default** (Tesseract pipeline +
manual/api classifier, reversible — nothing was integrated).

## 5. AC matrix (verified this session)

| AC | verdict | evidence |
|---|---|---|
| AC01 clean compose up | PASS (isolated) | `scripts/smoke.sh` on `aiarch-test :18080`, health OK, page opens (e2e title check) |
| AC02 batch incl. DOC/XLS/PDF/scan/PNG/JPEG | PARTIAL (honest) | all processed, controls OK; scans = `partial` by design; JPEG checked at runtime (OK); DOC/XLS only in image (LibreOffice), not local venv |
| AC03 RU text/table/scan, SHA unchanged | PARTIAL | controls in §3; original upload-to-archive SHA was not measured in this baseline |
| AC04 real free API | NOT RUN | no key in `.env`, `LLM_MODE=manual`; mocked adapter tests pass but are labeled mocked (no proof claim) |
| AC05 / AC06 / AC07 | PASS | smoke approve→finance/4-artifacts/index; idempotent re-approve; restart persistence; `/api/rebuild-index → ok` (2 entries) |
| AC08 errors | PARTIAL | broken PDF → `failed` w/ reason, `.exe` rejected at upload, neighbors proceed (PASS); mocked 429 → manual fallback (PASS, `tests/test_llm_adapter.py`); real 429 NOT RUN |
| AC09 external agent read | PASS | `test_AC09…` (index → content.md → control fact) |
| AC10 duplicates/traversal/prompt | PASS | `test_AC10…` + live duplicate rejection on test instance |
| AC11 portable bundle on clean env | NOT RUN | no clean independent Docker environment available |

Tests: `pytest tests/ --ignore=test_e2e` → **9 passed** (6 existing + 3 new
mocked-adapter). Playwright e2e vs isolated instance → **1 passed**.

## 6. Stop point / inputs needed

Per the issue contract, stopping at a verified checkpoint:

1. **Real documents**: 10–20 allowed docs + human-confirmed categories and
   control snippets/cells were not supplied — no pilot started, no gold
   labels fabricated.
2. **AC04**: needs key + explicit permission for external transfer
   (known free options exist, e.g. `docs/llm-providers.md` from an earlier
   session — not exercised here).
3. **Candidates**: integration needs legal clearance for the OpenRAIL-M
   weights (Indra, OCRia-nano-1) and an Ollama ≥0.35 upgrade decision (Tev1);
   re-benchmark only on a calmer host with real docs.
4. **AC11**: needs a clean independent Docker environment.

## Follow-up isolation check (2026-11-25)

A separately created disposable volume contained a synthetic original and
`INDEX.md`. SHA-256 of both files matched before and after a complete smoke
run in the independent `aiarch-test-d8b2f63feb6acd8d` project. Both disposable
volumes were removed afterwards. This checks protection of an independent
volume; it does not simulate every possible live Compose configuration.
The smoke also downloaded the archived synthetic DOCX and compared its bytes
with the uploaded fixture successfully.
