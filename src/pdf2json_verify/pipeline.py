from __future__ import annotations

from pathlib import Path
from typing import Any

from .extractor import extract_invoice_dual_path
from .page_parser import ParsedDocument, parse_pdf
from .schemas import ExtractionResult
from .verifier import verify_invoice


def extract_pdf(
    pdf_path: str | Path,
    dpi: int = 200,
    force_ocr: bool = False,
    vlm_api_key: str | None = None,
    vlm_base_url: str | None = None,
    vlm_model: str | None = None,
    vlm_override_payload: dict[str, Any] | None = None,
) -> tuple[ExtractionResult, ParsedDocument]:
    """
    End-to-end verifiable PDF-to-JSON pipeline:
    1. Page Router: native text+bbox vs. RapidOCR+bbox (normalized 0..1000)
    2. Dual-path Extraction: VLM (with block_id grounding) + layout heuristic
    3. Verification Layer: grounding, dual-path conflict, spatial alignment, arithmetic reconciliation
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

    result = ExtractionResult(
        document_name=path.name,
        num_pages=len(parsed.pages),
        pages=parsed.pages,
        invoice=invoice,
        exceptions=exceptions,
        summary=summary,
    )
    return result, parsed
