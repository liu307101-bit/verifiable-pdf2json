# Verifiable PDF → JSON (`verifiable-pdf2json`)

> **Don't sell "100% AI accuracy." Sell zero silent failures.**
> A layout-grounded, dual-path PDF-to-JSON extraction engine that combines **native PDF / OCR bounding boxes**, **VLM semantic extraction**, and **deterministic spatial + arithmetic verification** — routing uncertain, conflicting, or ungrounded fields to an actionable human-review queue with an interactive visual overlay.

![Interactive Review UI](docs/images/review_ui_preview.png)

---

## Why This Exists

Standard LLM/VLM PDF extraction typically hits ~88–92% accuracy and fails **silently**:
- A single misread digit (`$1,760.00` → `$1,768.00`) slips into downstream accounting.
- Hallucinated fields look identical to real ones in the output JSON.
- Multi-page tables silently drop rows without any warning.
- Reviewers have to manually hunt through PDFs to verify values.

**`verifiable-pdf2json`** solves this by treating extraction as a **verifiable pipeline**:

1. **Smart Page Router + CMap Integrity Guard**:
   - Native text PDFs go through `PyMuPDF` (zero OCR noise, zero OCR cost); scanned/image pages automatically route through `RapidOCR`.
   - **Corrupted CMap Auto-Fallback**: Inspects extracted characters for broken `ToUnicode` mappings (`U+FFFD`, PUA glyphs, placeholder/zero-alnum text layers) and automatically falls back to OCR (`CMAP_CORRUPTED_FALLBACK_OCR`).
2. **Vector-Graphics Table Grid + Font Metadata (`0–1000` Grounding)**:
   - Reconstructs physical table cells directly from PDF vector lines & rectangles (`page.get_drawings()`), handling multi-line descriptions inside a single cell without row-splitting errors.
   - Reads span-level `font_size` and `is_bold` flags to weight headers and vendor titles.
   - Assigns every text block a `block_id` (`P1_B0`, …) and normalized `[x_min, y_min, x_max, y_max]` coordinates on a `0–1000` grid.
3. **Dual-Path Extraction (OCR/Text + VLM) + Multi-Page Tables**:
   - Feeds both the page image(s) and indexed layout blocks to any OpenAI-compatible VLM (`gpt-4o-mini`, `gpt-4o`, Gemini, Qwen-VL, etc.) so the VLM grounds every extracted field to real `block_ids`.
   - Includes a **zero-API-key offline layout/vector-grid extractor** supporting multi-page line-item continuation.
4. **4-Layer Verification Engine + 300-DPI ROI Micro-Crop Arbiter**:
   - **Grounding Check**: Rejects any field that cannot trace back to a real `bbox` (`UNGROUNDED_HALLUCINATION`).
   - **Dual-Path Consistency**: Flags disagreements between VLM and OCR/text-layer (`OCR_VLM_CONFLICT`).
   - **ROI Micro-Crop Arbiter**: On conflicted or low-confidence fields, crops *only* that `bbox`, upscales it, and runs second-pass micro-OCR to arbitrate conflicts (`ROI_ARBITRATED`) without re-running the whole page.
   - **Spatial Layout Checks**: Detects outer-margin noise (`MARGIN_NOISE_SUSPECT`), misaligned table columns (`COLUMN_MISALIGNMENT`), and vertical row-gap anomalies (`ROW_GAP_ANOMALY`).
   - **Arithmetic Reconciliation**: Enforces `qty * unit_price == line_total`, `sum(line_totals) == subtotal`, and `subtotal + tax == total`.
5. **Interactive Visual Review (`review.html`) & Batch Audit Dashboard**:
   - Generates a self-contained HTML reviewer with color-coded bounding boxes (Green = `AUTO_VERIFIED`, Amber = warning/conflict, Red = error/hallucination) and click-to-highlight fields.
   - Includes a `batch` CLI command that processes a folder of PDFs into `batch_summary.csv` and an interactive `batch_report.html` dashboard.

---

## Architecture

```
PDF Input (Single or Multi-Page)
   │
   ▼
Page Router + CMap Integrity Guard (PyMuPDF)
   ├── Valid Native Text ──► Span Styles + Vector Grid (get_drawings) + TextBlocks
   └── Scanned / Bad CMap ─► RapidOCR TextBlocks (0–1000 BBox)
                                      │
                                      ▼
                    Dual-Path Extractor (VLM + Vector-Grid/Layout Heuristic)
                                      │
                                      ▼
                          4-Layer Verification Engine
                (Grounding · OCR/VLM Conflict · Spatial · Math)
                                      │
                                      ▼ (on conflict / low confidence)
                     300-DPI ROI Micro-Crop Second-Pass Arbiter
                                      │
                    ┌─────────────────┴─────────────────┐
                    ▼                                   ▼
           result.json + exceptions            review.html (Visual UI)
```

---

## Quick Start

```bash
pip install -r requirements.txt
pip install -e .
```

### 1. Run the Built-in 10-Document Benchmark (Works Offline)

```bash
pdf2json-verify benchmark --out out/benchmark
```

Measured benchmark results across 10 diverse scenarios:

| Document | Mode | Status | Auto-Verified | Exceptions | Triggered Flags |
|---|---|---|---|---|---|
| `invoice_01_native_clean.pdf` | Native Text | `AUTO_VERIFIED` | 21/21 (100%) | 0 | None |
| `invoice_02_scanned_clean.pdf` | OCR (Scanned) | `AUTO_VERIFIED` | 16/17 (100%) | 0 | None |
| `invoice_03_math_error.pdf` | Native Text | `NEEDS_REVIEW` | 16/17 (94%) | 1 | `LINE_MATH_MISMATCH` |
| `invoice_04_ocr_vlm_conflict.pdf` | Native Text | `NEEDS_REVIEW` | 11/13 (85%) | 2 | `OCR_VLM_CONFLICT` *(resolved `TOTAL_MISMATCH` via ROI)* |
| `invoice_05_hallucination.pdf` | Native Text | `NEEDS_REVIEW` | 15/17 (88%) | 3 | `LOW_OCR_CONFIDENCE`, `OCR_VLM_CONFLICT`, `UNGROUNDED_HALLUCINATION` |
| `invoice_06_multipage_clean.pdf` | Native Text (2p) | `AUTO_VERIFIED` | 25/25 (100%) | 0 | None |
| `invoice_07_row_gap_anomaly.pdf` | Native Text | `NEEDS_REVIEW` | 24/25 (96%) | 1 | `ROW_GAP_ANOMALY` |
| `invoice_08_missing_total.pdf` | Native Text | `NEEDS_REVIEW` | 11/13 (100%) | 1 | `MISSING_CRITICAL_FIELD` |
| `invoice_09_bordered_multiline.pdf` | Native Text (Vector Grid) | `AUTO_VERIFIED` | 17/17 (100%) | 0 | None |
| `invoice_10_corrupted_cmap.pdf` | OCR (CMap Fallback) | `AUTO_VERIFIED` | 16/17 (100%) | 0 | None |

### 2. Batch Process a Folder of PDFs

```bash
pdf2json-verify batch path/to/pdfs/ --out out/batch
```

Generates per-document `*.json` + `*_review.html`, `batch_summary.csv`, and an interactive `batch_report.html` audit dashboard:

![Batch Audit Dashboard](docs/images/batch_dashboard.png)

### 3. Extract a Single PDF (Offline or with VLM)

Offline (layout heuristic + OCR):
```bash
pdf2json-verify extract path/to/invoice.pdf --out out/
```

With an OpenAI-compatible VLM:
```bash
export VLM_API_KEY="sk-..."
export VLM_MODEL="gpt-4o-mini"
# Optional for OpenRouter / Gemini / vLLM / Ollama:
# export VLM_BASE_URL="https://openrouter.ai/api/v1"

pdf2json-verify extract path/to/invoice.pdf --out out/
```

---

## Running Tests

```bash
pytest -v
```

---

## Roadmap

- [x] Multi-page table continuation & cross-page reconciliation
- [x] Batch processing CLI with CSV + HTML audit dashboard export
- [ ] Additional document packs (Bank Statements, Purchase Orders, Customs Forms)
- [ ] Merged-cell table reconstruction for complex financial statements
