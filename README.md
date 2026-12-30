# Verifiable PDF → JSON (`verifiable-pdf2json`)

> **Don't sell "100% AI accuracy." Sell zero silent failures.**
> A layout-grounded, dual-path PDF-to-JSON extraction engine that combines **native PDF / OCR bounding boxes**, **VLM semantic extraction**, and **deterministic spatial + arithmetic verification** — routing uncertain or conflicting fields to an actionable human-review queue with an interactive visual overlay.

---

## Why This Exists

Standard LLM/VLM PDF extraction typically hits ~88–92% accuracy and fails **silently**:
- A single misread digit (`$1,760.00` → `$1,768.00`) slips into downstream accounting.
- Hallucinated fields look identical to real ones in the output JSON.
- Reviewers have to manually hunt through multi-page PDFs to verify values.

**`verifiable-pdf2json`** solves this by treating extraction as a **verifiable pipeline**:

1. **Smart Page Router**: Native text PDFs go through `PyMuPDF` (zero OCR noise, zero OCR cost); scanned/image pages automatically route through `RapidOCR`.
2. **0–1000 Layout Grounding**: Every text block is assigned a block ID (`P1_B0`, …) and normalized `[x_min, y_min, x_max, y_max]` coordinates on a `0–1000` grid.
3. **Dual-Path Extraction (OCR/Text + VLM)**:
   - Feeds both the page image and indexed layout blocks to any OpenAI-compatible VLM (`gpt-4o-mini`, `gpt-4o`, Gemini, Qwen-VL, etc.) so the VLM grounds every extracted field to real `block_ids`.
   - Includes a **zero-API-key offline heuristic path** for local testing and deterministic baselines.
4. **4-Layer Verification Engine**:
   - **Grounding Check**: Rejects any field that cannot trace back to a real `bbox` (`UNGROUNDED_HALLUCINATION`).
   - **Dual-Path Consistency**: Flags disagreements between VLM and OCR/text-layer (`OCR_VLM_CONFLICT`).
   - **Spatial Layout Checks**: Detects outer-margin noise (`MARGIN_NOISE_SUSPECT`), misaligned table columns (`COLUMN_MISALIGNMENT`), and vertical row-gap anomalies (`ROW_GAP_ANOMALY`).
   - **Arithmetic Reconciliation**: Enforces `qty * unit_price == line_total`, `sum(line_totals) == subtotal`, and `subtotal + tax == total`.
5. **Interactive Visual Review (`review.html`)**: Generates a self-contained HTML reviewer with color-coded bounding boxes (Green = `AUTO_VERIFIED`, Amber = warning/conflict, Red = error/hallucination) and click-to-highlight fields.

---

## Architecture

```
PDF Input
   │
   ▼
Page Router (PyMuPDF)
   ├── Native Text Layer ──► Cell-Grouped TextBlocks (0–1000 BBox)
   └── Scanned / Image   ──► RapidOCR TextBlocks (0–1000 BBox)
                                      │
                                      ▼
                    Dual-Path Extractor (VLM + Layout Heuristic)
                                      │
                                      ▼
                          4-Layer Verification Engine
                (Grounding · OCR/VLM Conflict · Spatial · Math)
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

### 1. Run the Built-in 5-Document Benchmark (Works Offline)

```bash
pdf2json-verify benchmark --out out/benchmark
```

Sample output:

| Document | Mode | Status | Auto-Verified | Exceptions | Triggered Flags |
|---|---|---|---|---|---|
| `invoice_01_native_clean.pdf` | Native Text | `AUTO_VERIFIED` | 21/21 (100%) | 0 | None |
| `invoice_02_scanned_clean.pdf` | OCR (Scanned) | `AUTO_VERIFIED` | 16/17 (100%) | 0 | None |
| `invoice_03_math_error.pdf` | Native Text | `NEEDS_REVIEW` | 16/17 (94%) | 1 | `LINE_MATH_MISMATCH` |
| `invoice_04_ocr_vlm_conflict.pdf` | Native Text | `NEEDS_REVIEW` | 11/13 (85%) | 3 | `OCR_VLM_CONFLICT`, `TOTAL_MISMATCH` |
| `invoice_05_hallucination.pdf` | Native Text | `NEEDS_REVIEW` | 15/17 (88%) | 3 | `LOW_OCR_CONFIDENCE`, `OCR_VLM_CONFLICT`, `UNGROUNDED_HALLUCINATION` |

Open any `out/benchmark/*_review.html` in your browser to inspect the interactive bounding-box review UI.

### 2. Extract a Single PDF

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

- [ ] Multi-page table continuation & merged cell reconstruction
- [ ] Additional document packs (Bank Statements, Purchase Orders, Customs Forms)
- [ ] Batch processing CLI with CSV/Parquet audit summary export
