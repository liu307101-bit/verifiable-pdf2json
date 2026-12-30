from __future__ import annotations

from pathlib import Path

from .page_parser import parse_pdf
from .pipeline import extract_pdf
from .review_html import render_review_html
from .sample_gen import generate_sample_invoices


def _build_simulated_vlm_conflict_payload(pdf_path: Path) -> dict:
    """Simulate a VLM misreading '1,760.00' as '1,768.00' while grounded to the real block."""
    parsed = parse_pdf(str(pdf_path))
    blocks = parsed.pages[0].blocks
    bid_map = {b.text: b.block_id for b in blocks}

    def _find(substr: str) -> list[str]:
        return [bid for txt, bid in bid_map.items() if substr in txt][:1]

    return {
        "invoice_number": {"value": "INV-2026-109", "block_ids": _find("INV-2026-109")},
        "invoice_date": {"value": "2026-11-12", "block_ids": _find("2026-11-12")},
        "due_date": {"value": "2026-11-26", "block_ids": _find("2026-11-26")},
        "vendor_name": {"value": "Vertex Security Audit", "block_ids": _find("Vertex Security")},
        "customer_name": {"value": "Harbor FinTech", "block_ids": _find("Harbor FinTech")},
        "currency": {"value": "USD", "block_ids": _find("$1,760.00")},
        "subtotal": {"value": 1600.00, "block_ids": _find("$1,600.00")},
        "tax": {"value": 160.00, "block_ids": _find("$160.00")},
        "total": {"value": 1768.00, "block_ids": _find("$1,760.00")},  # Deliberate VLM vs OCR conflict!
        "line_items": [
            {
                "description": {"value": "Penetration Testing", "block_ids": _find("Penetration")},
                "quantity": {"value": 8, "block_ids": _find("8")},
                "unit_price": {"value": 200.00, "block_ids": _find("$200.00")},
                "line_total": {"value": 1600.00, "block_ids": _find("$1,600.00")},
            }
        ],
    }


def _build_simulated_hallucination_payload(pdf_path: Path) -> dict:
    """Simulate a VLM hallucinating an ungrounded 'discount/tax' or 'po_number' with no block_ids."""
    parsed = parse_pdf(str(pdf_path))
    blocks = parsed.pages[0].blocks
    bid_map = {b.text: b.block_id for b in blocks}

    def _find(substr: str) -> list[str]:
        return [bid for txt, bid in bid_map.items() if substr in txt][:1]

    return {
        "invoice_number": {"value": "INV-2026-205", "block_ids": _find("INV-2026-205")},
        "invoice_date": {"value": "2026-11-18", "block_ids": _find("2026-11-18")},
        "due_date": {"value": "2026-12-02", "block_ids": _find("2026-12-02")},
        "vendor_name": {"value": "Metro Office Supply", "block_ids": _find("Metro Office")},
        "customer_name": {"value": "Cascade Media (Hallucinated HQ)", "block_ids": []},  # Ungrounded!
        "currency": {"value": "USD", "block_ids": _find("$864.00")},
        "subtotal": {"value": 800.00, "block_ids": _find("$800.00")},
        "tax": {"value": 64.00, "block_ids": _find("$64.00")},
        "total": {"value": 864.00, "block_ids": _find("$864.00")},
        "line_items": [
            {
                "description": {"value": "Ergonomic Desk Chair", "block_ids": _find("Ergonomic")},
                "quantity": {"value": 2, "block_ids": _find("2")},
                "unit_price": {"value": 320.00, "block_ids": _find("$320.00")},
                "line_total": {"value": 640.00, "block_ids": _find("$640.00")},
            },
            {
                "description": {"value": "4K Monitor Stand", "block_ids": _find("Monitor Stand")},
                "quantity": {"value": 2, "block_ids": _find("2")},
                "unit_price": {"value": 80.00, "block_ids": _find("$80.00")},
                "line_total": {"value": 160.00, "block_ids": _find("$160.00")},
            },
        ],
    }


def run_benchmark(out_dir: Path) -> None:
    samples_dir = out_dir / "samples"
    pdfs = generate_sample_invoices(samples_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print("\n| Document | Mode | Status | Auto-Verified | Exceptions | Triggered Flags |")
    print("|---|---|---|---|---|---|")

    for pdf in pdfs:
        override = None
        if "ocr_vlm_conflict" in pdf.name:
            override = _build_simulated_vlm_conflict_payload(pdf)
        elif "hallucination" in pdf.name:
            override = _build_simulated_hallucination_payload(pdf)

        result, parsed = extract_pdf(pdf, vlm_override_payload=override)

        (out_dir / f"{pdf.stem}.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
        (out_dir / f"{pdf.stem}_review.html").write_text(
            render_review_html(result, parsed), encoding="utf-8"
        )

        mode = "OCR (Scanned)" if result.pages[0].is_scanned else "Native Text"
        flags = sorted({e.code for e in result.exceptions})
        flags_str = ", ".join(flags) if flags else "None"
        s = result.summary
        print(
            f"| {pdf.name} | {mode} | {s.overall_status} | "
            f"{s.auto_verified_fields}/{s.total_fields} ({s.auto_pass_rate * 100:.0f}%) | "
            f"{len(result.exceptions)} | {flags_str} |"
        )
    print(f"\nBenchmark outputs & interactive review HTMLs saved to: {out_dir}")
