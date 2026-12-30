from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def _draw_invoice_pdf(
    path: Path,
    vendor: str,
    inv_num: str,
    inv_date: str,
    due_date: str,
    customer: str,
    items: list[tuple[str, str, str, str]],
    subtotal: str,
    tax: str,
    total: str,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=letter)
    w, h = letter

    # Header
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, h - 55, vendor)

    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(w - 50, h - 55, "INVOICE")

    c.setFont("Helvetica", 10)
    c.drawString(50, h - 90, f"Bill To: {customer}")
    c.drawRightString(w - 50, h - 85, f"Invoice #: {inv_num}")
    c.drawRightString(w - 50, h - 100, f"Invoice Date: {inv_date}")
    c.drawRightString(w - 50, h - 115, f"Due Date: {due_date}")

    # Table Header
    y = h - 165
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Description")
    c.drawRightString(360, y, "Qty")
    c.drawRightString(455, y, "Unit Price")
    c.drawRightString(w - 50, y, "Amount")
    c.line(50, y - 6, w - 50, y - 6)

    # Line items
    c.setFont("Helvetica", 10)
    y -= 26
    for desc, qty, price, amt in items:
        c.drawString(50, y, desc)
        c.drawRightString(360, y, qty)
        c.drawRightString(455, y, price)
        c.drawRightString(w - 50, y, amt)
        y -= 22

    # Totals
    y -= 15
    c.line(350, y + 10, w - 50, y + 10)
    c.drawString(360, y - 5, "Subtotal:")
    c.drawRightString(w - 50, y - 5, subtotal)
    c.drawString(360, y - 22, "Tax:")
    c.drawRightString(w - 50, y - 22, tax)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(360, y - 42, "Total:")
    c.drawRightString(w - 50, y - 42, total)

    c.save()


def _convert_to_scanned_pdf(src_pdf: Path, dst_pdf: Path, dpi: int = 180) -> None:
    """Rasterize a native PDF into an image-only PDF to simulate a scanned document."""
    doc = fitz.open(str(src_pdf))
    out_doc = fitz.open()
    mat = fitz.Matrix(dpi / 72.0, dpi / 72.0)
    for page in doc:
        pix = page.get_pixmap(matrix=mat, alpha=False)
        new_page = out_doc.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(page.rect, pixmap=pix)
    out_doc.save(str(dst_pdf))
    out_doc.close()
    doc.close()


def generate_sample_invoices(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []

    # 1. Native clean invoice
    p1 = out_dir / "invoice_01_native_clean.pdf"
    _draw_invoice_pdf(
        p1,
        vendor="Apex Cloud Solutions LLC",
        inv_num="INV-2026-001",
        inv_date="2026-11-01",
        due_date="2026-11-15",
        customer="Northwind Traders Inc.",
        items=[
            ("GPU Compute Cluster (Hours)", "40", "$25.00", "$1,000.00"),
            ("Data Pipeline Setup", "1", "$450.00", "$450.00"),
            ("Technical Support Retainer", "2", "$150.00", "$300.00"),
        ],
        subtotal="$1,750.00",
        tax="$140.00",
        total="$1,890.00",
    )
    paths.append(p1)

    # 2. Scanned (image-only) clean invoice
    p2_tmp = out_dir / "_tmp_scanned.pdf"
    p2 = out_dir / "invoice_02_scanned_clean.pdf"
    _draw_invoice_pdf(
        p2_tmp,
        vendor="Pacific Logistics Group",
        inv_num="INV-2026-042",
        inv_date="2026-11-05",
        due_date="2026-12-05",
        customer="BlueWave Retail",
        items=[
            ("Air Freight Pallet Handling", "5", "$120.00", "$600.00"),
            ("Customs Brokerage Fee", "1", "$180.00", "$180.00"),
        ],
        subtotal="$780.00",
        tax="$78.00",
        total="$858.00",
    )
    _convert_to_scanned_pdf(p2_tmp, p2)
    p2_tmp.unlink(missing_ok=True)
    paths.append(p2)

    # 3. Invoice with deliberate arithmetic error (subtotal / total mismatch)
    p3 = out_dir / "invoice_03_math_error.pdf"
    _draw_invoice_pdf(
        p3,
        vendor="Summit Design Studio",
        inv_num="INV-2026-088",
        inv_date="2026-11-10",
        due_date="2026-11-24",
        customer="Evergreen Labs",
        items=[
            ("UI/UX Wireframe Package", "10", "$110.00", "$1,100.00"),
            ("Design System Tokens", "4", "$100.00", "$450.00"),  # Deliberate: 4*100 != 450
        ],
        subtotal="$1,550.00",
        tax="$155.00",
        total="$1,705.00",
    )
    paths.append(p3)

    # 4. Invoice for simulated VLM/OCR conflict test
    p4 = out_dir / "invoice_04_ocr_vlm_conflict.pdf"
    _draw_invoice_pdf(
        p4,
        vendor="Vertex Security Audit",
        inv_num="INV-2026-109",
        inv_date="2026-11-12",
        due_date="2026-11-26",
        customer="Harbor FinTech",
        items=[
            ("Penetration Testing", "8", "$200.00", "$1,600.00"),
        ],
        subtotal="$1,600.00",
        tax="$160.00",
        total="$1,760.00",
    )
    paths.append(p4)

    # 5. Invoice for simulated ungrounded VLM hallucination test
    p5 = out_dir / "invoice_05_hallucination.pdf"
    _draw_invoice_pdf(
        p5,
        vendor="Metro Office Supply",
        inv_num="INV-2026-205",
        inv_date="2026-11-18",
        due_date="2026-12-02",
        customer="Cascade Media",
        items=[
            ("Ergonomic Desk Chair", "2", "$320.00", "$640.00"),
            ("4K Monitor Stand", "2", "$80.00", "$160.00"),
        ],
        subtotal="$800.00",
        tax="$64.00",
        total="$864.00",
    )
    paths.append(p5)

    # 6. Multi-page clean invoice (line items span Page 1 -> Page 2)
    p6 = out_dir / "invoice_06_multipage_clean.pdf"
    c = canvas.Canvas(str(p6), pagesize=letter)
    w, h = letter
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, h - 55, "Nordic Enterprise Systems")
    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(w - 50, h - 55, "INVOICE")
    c.setFont("Helvetica", 10)
    c.drawString(50, h - 90, "Bill To: Orion Manufacturing")
    c.drawRightString(w - 50, h - 85, "Invoice #: INV-2026-310")
    c.drawRightString(w - 50, h - 100, "Invoice Date: 2026-11-20")
    c.drawRightString(w - 50, h - 115, "Due Date: 2026-12-20")

    y = h - 165
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Description")
    c.drawRightString(360, y, "Qty")
    c.drawRightString(455, y, "Unit Price")
    c.drawRightString(w - 50, y, "Amount")
    c.line(50, y - 6, w - 50, y - 6)
    c.setFont("Helvetica", 10)
    y -= 26
    for desc, qty, price, amt in [
        ("Kubernetes Cluster Node", "4", "$250.00", "$1,000.00"),
        ("Managed Postgres HA", "2", "$300.00", "$600.00"),
    ]:
        c.drawString(50, y, desc)
        c.drawRightString(360, y, qty)
        c.drawRightString(455, y, price)
        c.drawRightString(w - 50, y, amt)
        y -= 22
    c.showPage()

    # Page 2 continuation (no repeated header)
    c.setFont("Helvetica", 9)
    c.drawString(50, h - 35, "Page 2 of 2")
    c.setFont("Helvetica", 10)
    y = h - 80
    for desc, qty, price, amt in [
        ("Dedicated Support SLA", "1", "$500.00", "$500.00"),
        ("Security Compliance Audit", "2", "$400.00", "$800.00"),
    ]:
        c.drawString(50, y, desc)
        c.drawRightString(360, y, qty)
        c.drawRightString(455, y, price)
        c.drawRightString(w - 50, y, amt)
        y -= 22
    y -= 15
    c.line(350, y + 10, w - 50, y + 10)
    c.drawString(360, y - 5, "Subtotal:")
    c.drawRightString(w - 50, y - 5, "$2,900.00")
    c.drawString(360, y - 22, "Tax:")
    c.drawRightString(w - 50, y - 22, "$290.00")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(360, y - 42, "Total:")
    c.drawRightString(w - 50, y - 42, "$3,190.00")
    c.save()
    paths.append(p6)

    # 7. Row-gap anomaly invoice (large vertical gap between row 2 and row 3)
    p7 = out_dir / "invoice_07_row_gap_anomaly.pdf"
    c = canvas.Canvas(str(p7), pagesize=letter)
    w, h = letter
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, h - 55, "Delta Freight Corp")
    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(w - 50, h - 55, "INVOICE")
    c.setFont("Helvetica", 10)
    c.drawString(50, h - 90, "Bill To: Summit Retail")
    c.drawRightString(w - 50, h - 85, "Invoice #: INV-2026-404")
    c.drawRightString(w - 50, h - 100, "Invoice Date: 2026-11-22")
    c.drawRightString(w - 50, h - 115, "Due Date: 2026-12-06")
    y = h - 165
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Description")
    c.drawRightString(360, y, "Qty")
    c.drawRightString(455, y, "Unit Price")
    c.drawRightString(w - 50, y, "Amount")
    c.line(50, y - 6, w - 50, y - 6)
    c.setFont("Helvetica", 10)
    row_positions = [
        (h - 191, "Pallet Shipping Zone A", "3", "$100.00", "$300.00"),
        (h - 213, "Pallet Shipping Zone B", "2", "$150.00", "$300.00"),
        (h - 235, "Pallet Shipping Zone C", "1", "$100.00", "$100.00"),
        # Deliberate 66pt gap (3x normal 22pt) simulating an unparsed/skipped row!
        (h - 301, "Cold Chain Surcharge", "1", "$120.00", "$120.00"),
    ]
    for ry, desc, qty, price, amt in row_positions:
        c.drawString(50, ry, desc)
        c.drawRightString(360, ry, qty)
        c.drawRightString(455, ry, price)
        c.drawRightString(w - 50, ry, amt)
    y = h - 342
    c.line(350, y + 10, w - 50, y + 10)
    c.drawString(360, y - 5, "Subtotal:")
    c.drawRightString(w - 50, y - 5, "$820.00")
    c.drawString(360, y - 22, "Tax:")
    c.drawRightString(w - 50, y - 22, "$82.00")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(360, y - 42, "Total:")
    c.drawRightString(w - 50, y - 42, "$902.00")
    c.save()
    paths.append(p7)

    # 8. Missing critical field (grand total omitted)
    p8 = out_dir / "invoice_08_missing_total.pdf"
    c = canvas.Canvas(str(p8), pagesize=letter)
    w, h = letter
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, h - 55, "Beacon Consulting Group")
    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(w - 50, h - 55, "INVOICE")
    c.setFont("Helvetica", 10)
    c.drawString(50, h - 90, "Bill To: Atlas Ventures")
    c.drawRightString(w - 50, h - 85, "Invoice #: INV-2026-501")
    c.drawRightString(w - 50, h - 100, "Invoice Date: 2026-11-25")
    c.drawRightString(w - 50, h - 115, "Due Date: 2026-12-10")
    y = h - 165
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Description")
    c.drawRightString(360, y, "Qty")
    c.drawRightString(455, y, "Unit Price")
    c.drawRightString(w - 50, y, "Amount")
    c.line(50, y - 6, w - 50, y - 6)
    c.setFont("Helvetica", 10)
    c.drawString(50, h - 191, "Strategy Workshop")
    c.drawRightString(360, h - 191, "1")
    c.drawRightString(455, h - 191, "$1,200.00")
    c.drawRightString(w - 50, h - 191, "$1,200.00")
    y = h - 230
    c.line(350, y + 10, w - 50, y + 10)
    c.drawString(360, y - 5, "Subtotal:")
    c.drawRightString(w - 50, y - 5, "$1,200.00")
    c.save()
    paths.append(p8)

    # 9. Bordered vector-grid invoice with multi-line description inside a single cell
    p9 = out_dir / "invoice_09_bordered_multiline.pdf"
    c = canvas.Canvas(str(p9), pagesize=letter)
    w, h = letter
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, h - 55, "Kestrel Robotics Inc.")
    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(w - 50, h - 55, "INVOICE")
    c.setFont("Helvetica", 10)
    c.drawString(50, h - 90, "Bill To: Titan Aerospace")
    c.drawRightString(w - 50, h - 85, "Invoice #: INV-2026-612")
    c.drawRightString(w - 50, h - 100, "Invoice Date: 2026-11-28")
    c.drawRightString(w - 50, h - 115, "Due Date: 2026-12-12")

    # Draw full vector table grid: x=[50, 320, 385, 475, w-50], y=[h-155, h-180, h-222, h-252]
    xs = [50, 320, 385, 475, w - 50]
    ys = [h - 155, h - 180, h - 222, h - 252]
    c.grid(xs, ys)

    c.setFont("Helvetica-Bold", 10)
    c.drawString(56, h - 171, "Description")
    c.drawString(332, h - 171, "Qty")
    c.drawString(395, h - 171, "Unit Price")
    c.drawString(485, h - 171, "Amount")

    c.setFont("Helvetica", 10)
    # Row 1: two-line description inside a single cell!
    c.drawString(56, h - 196, "LiDAR Sensor Array v2")
    c.drawString(56, h - 210, "(Calibrated + Firmware)")
    c.drawRightString(375, h - 200, "2")
    c.drawRightString(465, h - 200, "$750.00")
    c.drawRightString(w - 56, h - 200, "$1,500.00")

    # Row 2
    c.drawString(56, h - 240, "Field Integration Support")
    c.drawRightString(375, h - 240, "1")
    c.drawRightString(465, h - 240, "$300.00")
    c.drawRightString(w - 56, h - 240, "$300.00")

    y = h - 290
    c.drawString(360, y - 5, "Subtotal:")
    c.drawRightString(w - 50, y - 5, "$1,800.00")
    c.drawString(360, y - 22, "Tax:")
    c.drawRightString(w - 50, y - 22, "$180.00")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(360, y - 42, "Total:")
    c.drawRightString(w - 50, y - 42, "$1,980.00")
    c.save()
    paths.append(p9)

    # 10. Corrupted ToUnicode CMap PDF (clean visual image + garbled invisible text layer)
    p10_tmp = out_dir / "_tmp_cmap.pdf"
    p10 = out_dir / "invoice_10_corrupted_cmap.pdf"
    _draw_invoice_pdf(
        p10_tmp,
        vendor="Helios Semiconductor",
        inv_num="INV-2026-777",
        inv_date="2026-11-30",
        due_date="2026-12-30",
        customer="Quantum Devices",
        items=[
            ("Wafer Inspection Lot", "3", "$400.00", "$1,200.00"),
            ("Cleanroom Packaging", "1", "$150.00", "$150.00"),
        ],
        subtotal="$1,350.00",
        tax="$135.00",
        total="$1,485.00",
    )
    src_doc = fitz.open(str(p10_tmp))
    out_doc = fitz.open()
    mat = fitz.Matrix(180 / 72.0, 180 / 72.0)
    for page in src_doc:
        pix = page.get_pixmap(matrix=mat, alpha=False)
        new_page = out_doc.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(page.rect, pixmap=pix)
        # Inject garbled hidden text layer (render_mode=3 = invisible)
        new_page.insert_text(
            (50, 50),
            "\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd \ufffd\ufffd\ufffd\ufffd \ufffd\ufffd\ufffd\ufffd \ufffd\ufffd\ufffd\ufffd \ufffd\ufffd\ufffd\ufffd",
            fontsize=10,
            render_mode=3,
        )
    out_doc.save(str(p10))
    out_doc.close()
    src_doc.close()
    p10_tmp.unlink(missing_ok=True)
    paths.append(p10)

    return paths
