from pathlib import Path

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
