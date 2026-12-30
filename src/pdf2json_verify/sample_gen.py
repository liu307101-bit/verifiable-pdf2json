from __future__ import annotations

from pathlib import Path

import fitz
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

    return paths
