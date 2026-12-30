from pdf2json_verify.schemas import (
    BBox,
    ExtractedField,
    FieldStatus,
    InvoiceData,
    LineItem,
)
from pdf2json_verify.verifier import verify_invoice


def _grounded(val, bbox=(100, 100, 200, 120), ocr_val=None, vlm_val=None):
    return ExtractedField(
        value=val,
        ocr_value=ocr_val if ocr_val is not None else str(val),
        vlm_value=vlm_val,
        bbox=BBox(x_min=bbox[0], y_min=bbox[1], x_max=bbox[2], y_max=bbox[3]),
        source_page=1,
        block_ids=["P1_B0"],
        confidence=0.98,
    )


def test_clean_invoice_auto_verified():
    inv = InvoiceData(
        invoice_number=_grounded("INV-001"),
        invoice_date=_grounded("2026-11-01"),
        due_date=_grounded("2026-11-15"),
        vendor_name=_grounded("Apex Cloud"),
        customer_name=_grounded("Northwind"),
        currency=_grounded("USD"),
        subtotal=_grounded(300.0),
        tax=_grounded(30.0),
        total=_grounded(330.0),
        line_items=[
            LineItem(
                row_index=1,
                description=_grounded("Item A", (50, 300, 250, 320)),
                quantity=_grounded(2, (500, 300, 540, 320)),
                unit_price=_grounded(100.0, (650, 300, 720, 320)),
                line_total=_grounded(200.0, (820, 300, 900, 320)),
            ),
            LineItem(
                row_index=2,
                description=_grounded("Item B", (50, 330, 250, 350)),
                quantity=_grounded(1, (500, 330, 540, 350)),
                unit_price=_grounded(100.0, (650, 330, 720, 350)),
                line_total=_grounded(100.0, (820, 330, 900, 350)),
            ),
        ],
    )
    _, exceptions, summary = verify_invoice(inv)
    assert summary.overall_status == "AUTO_VERIFIED"
    assert exceptions == []
    assert inv.total.status == FieldStatus.AUTO_VERIFIED


def test_ungrounded_hallucination_flagged():
    inv = InvoiceData(
        invoice_number=_grounded("INV-002"),
        vendor_name=ExtractedField(value="Ghost Vendor", block_ids=[], bbox=None, confidence=0.9),
        total=_grounded(100.0),
    )
    _, exceptions, summary = verify_invoice(inv)
    assert summary.overall_status == "NEEDS_REVIEW"
    codes = {e.code for e in exceptions}
    assert "UNGROUNDED_HALLUCINATION" in codes
    assert inv.vendor_name.status == FieldStatus.NEEDS_REVIEW


def test_ocr_vlm_conflict_flagged():
    inv = InvoiceData(
        invoice_number=_grounded("INV-003"),
        total=_grounded(1768.0, ocr_val="$1,760.00", vlm_val="1768.0"),
    )
    _, exceptions, summary = verify_invoice(inv)
    assert summary.overall_status == "NEEDS_REVIEW"
    assert any(e.code == "OCR_VLM_CONFLICT" for e in exceptions)


def test_arithmetic_mismatch_flagged():
    inv = InvoiceData(
        invoice_number=_grounded("INV-004"),
        subtotal=_grounded(500.0),
        tax=_grounded(50.0),
        total=_grounded(550.0),
        line_items=[
            LineItem(
                row_index=1,
                description=_grounded("Service", (50, 300, 250, 320)),
                quantity=_grounded(4, (500, 300, 540, 320)),
                unit_price=_grounded(100.0, (650, 300, 720, 320)),
                line_total=_grounded(450.0, (820, 300, 900, 320)),
            )
        ],
    )
    _, exceptions, summary = verify_invoice(inv)
    assert summary.overall_status == "NEEDS_REVIEW"
    codes = {e.code for e in exceptions}
    assert "LINE_MATH_MISMATCH" in codes
    assert "SUBTOTAL_MISMATCH" in codes
