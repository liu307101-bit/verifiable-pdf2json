from pathlib import Path

from pdf2json_verify.batch import run_batch
from pdf2json_verify.pipeline import extract_pdf
from pdf2json_verify.review_html import render_review_html
from pdf2json_verify.sample_gen import generate_sample_invoices


def test_end_to_end_native_and_math_error(tmp_path: Path):
    pdfs = generate_sample_invoices(tmp_path)
    clean_pdf = next(p for p in pdfs if "native_clean" in p.name)
    math_err_pdf = next(p for p in pdfs if "math_error" in p.name)

    res_clean, parsed_clean = extract_pdf(clean_pdf)
    assert res_clean.summary.overall_status == "AUTO_VERIFIED"
    assert res_clean.invoice.invoice_number.value == "INV-2026-001"
    assert res_clean.invoice.total.value == 1890.0
    assert len(res_clean.invoice.line_items) == 3

    html_doc = render_review_html(res_clean, parsed_clean)
    assert "AUTO_VERIFIED" in html_doc
    assert "INV-2026-001" in html_doc

    res_err, _ = extract_pdf(math_err_pdf)
    assert res_err.summary.overall_status == "NEEDS_REVIEW"
    assert any(e.code == "LINE_MATH_MISMATCH" for e in res_err.exceptions)


def test_multipage_row_gap_and_missing_total(tmp_path: Path):
    pdfs = generate_sample_invoices(tmp_path)
    multipage_pdf = next(p for p in pdfs if "multipage_clean" in p.name)
    row_gap_pdf = next(p for p in pdfs if "row_gap_anomaly" in p.name)
    missing_tot_pdf = next(p for p in pdfs if "missing_total" in p.name)

    res_mp, _ = extract_pdf(multipage_pdf)
    assert res_mp.num_pages == 2
    assert len(res_mp.invoice.line_items) == 4
    assert res_mp.invoice.total.value == 3190.0
    assert res_mp.summary.overall_status == "AUTO_VERIFIED"

    res_gap, _ = extract_pdf(row_gap_pdf)
    assert res_gap.summary.overall_status == "NEEDS_REVIEW"
    assert any(e.code == "ROW_GAP_ANOMALY" for e in res_gap.exceptions)

    res_miss, _ = extract_pdf(missing_tot_pdf)
    assert res_miss.summary.overall_status == "NEEDS_REVIEW"
    assert any(e.code == "MISSING_CRITICAL_FIELD" for e in res_miss.exceptions)


def test_batch_export(tmp_path: Path):
    samples_dir = tmp_path / "samples"
    out_dir = tmp_path / "batch_out"
    pdfs = generate_sample_invoices(samples_dir)
    # Keep only 2 fast native PDFs for unit test speed
    for p in pdfs:
        if "scanned" in p.name:
            p.unlink()

    rows = run_batch(samples_dir, out_dir)
    assert len(rows) == 9
    assert (out_dir / "batch_summary.csv").exists()
    assert (out_dir / "batch_report.html").exists()


def test_vector_grid_cmap_guard_and_roi_arbiter(tmp_path: Path):
    from pdf2json_verify.benchmark import _build_simulated_vlm_conflict_payload

    pdfs = generate_sample_invoices(tmp_path)
    bordered_pdf = next(p for p in pdfs if "bordered_multiline" in p.name)
    cmap_pdf = next(p for p in pdfs if "corrupted_cmap" in p.name)
    conflict_pdf = next(p for p in pdfs if "ocr_vlm_conflict" in p.name)

    # 1. Bordered vector-grid with multi-line description inside a single cell
    res_grid, _ = extract_pdf(bordered_pdf)
    assert res_grid.summary.overall_status == "AUTO_VERIFIED"
    assert len(res_grid.pages[0].grid_cells) >= 12
    assert len(res_grid.invoice.line_items) == 2
    assert "Calibrated + Firmware" in str(res_grid.invoice.line_items[0].description.value)
    assert res_grid.invoice.total.value == 1980.0

    # 2. Corrupted ToUnicode CMap auto-falls back to RapidOCR
    res_cmap, _ = extract_pdf(cmap_pdf)
    assert res_cmap.pages[0].fallback_reason == "CMAP_CORRUPTED_FALLBACK_OCR"
    assert res_cmap.pages[0].is_scanned is True
    assert res_cmap.invoice.total.value == 1485.0

    # 3. ROI micro-crop arbiter resolves numeric OCR/VLM conflict when math reconciles
    override = _build_simulated_vlm_conflict_payload(conflict_pdf)
    res_roi, _ = extract_pdf(conflict_pdf, vlm_override_payload=override, enable_roi_arbiter=True)
    assert res_roi.invoice.total.value == 1760.0
    assert "ROI_ARBITRATED" in res_roi.invoice.total.flags
    assert any("[ROI Micro-Crop:" in e.message for e in res_roi.exceptions)

