from __future__ import annotations

from pathlib import Path
from typing import Any

from .extractor import extract_invoice_dual_path
from .page_parser import ParsedDocument, parse_pdf
from .roi_arbiter import arbitrate_conflicts_with_roi
from .schemas import ExtractionResult
from .verifier import verify_invoice


def extract_pdf(
    pdf_path: str | Path,
    dpi: int = 200,
    force_ocr: bool = False,
    enable_roi_arbiter: bool = True,
    vlm_api_key: str | None = None,
    vlm_base_url: str | None = None,
    vlm_model: str | None = None,
    vlm_override_payload: dict[str, Any] | None = None,
) -> tuple[ExtractionResult, ParsedDocument]:
    """
    End-to-end verifiable PDF-to-JSON pipeline:
    1. Page Router + CMap Guard + Vector Grid: native text+bbox vs. RapidOCR+bbox (0..1000)
    2. Dual-path Extraction: VLM (with block_id grounding) + layout/vector-grid heuristic
    3. Verification Layer: grounding, dual-path conflict, spatial alignment, arithmetic reconciliation
    4. ROI Micro-Crop Arbiter: second-pass high-res crop OCR on conflicted/low-confidence fields
    """
    path = Path(pdf_path)
    parsed = parse_pdf(str(path), dpi=dpi, force_ocr=force_ocr)

    invoice = extract_invoice_dual_path(
        pages=parsed.pages,
        page_images_b64=parsed.page_images_b64,
        vlm_api_key=vlm_api_key,
        vlm_base_url=vlm_base_url,
        vlm_model=vlm_model,
        vlm_override_payload=vlm_override_payload,
    )

    invoice, exceptions, summary = verify_invoice(invoice)

    if enable_roi_arbiter and any(
        e.code in {"OCR_VLM_CONFLICT", "LOW_OCR_CONFIDENCE"} for e in exceptions
    ):
        invoice, exceptions, arbitrated = arbitrate_conflicts_with_roi(invoice, exceptions, parsed)
        if arbitrated > 0:
            # Re-run arithmetic/summary check after ROI value arbitration while preserving ROI notes
            roi_notes = {e.field_path: e.message for e in exceptions if "[ROI Micro-Crop:" in e.message}
            invoice, exceptions, summary = verify_invoice(invoice)
            for e in exceptions:
                if e.field_path in roi_notes and "[ROI Micro-Crop:" not in e.message:
                    e.message = roi_notes[e.field_path]

    result = ExtractionResult(
        document_name=path.name,
        num_pages=len(parsed.pages),
        pages=parsed.pages,
        invoice=invoice,
        exceptions=exceptions,
        summary=summary,
    )
    return result, parsed
