from __future__ import annotations

import base64
import io

import numpy as np
from PIL import Image

from .extractor import parse_number
from .page_parser import ParsedDocument, _get_ocr_engine
from .schemas import BBox, ExceptionItem, ExtractedField, InvoiceData


def crop_bbox_image(page_img_b64: str, bbox: BBox, pad: int = 12, upscale: int = 2) -> Image.Image:
    """Crop a normalized 0..1000 bbox from the rendered page image and upscale for crisp OCR."""
    raw = base64.b64decode(page_img_b64)
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    w, h = img.size

    x0 = max(0, int((max(0, bbox.x_min - pad) / 1000.0) * w))
    y0 = max(0, int((max(0, bbox.y_min - pad) / 1000.0) * h))
    x1 = min(w, int((min(1000, bbox.x_max + pad) / 1000.0) * w))
    y1 = min(h, int((min(1000, bbox.y_max + pad) / 1000.0) * h))

    crop = img.crop((x0, y0, max(x0 + 4, x1), max(y0 + 4, y1)))
    if upscale > 1:
        crop = crop.resize((crop.width * upscale, crop.height * upscale), Image.Resampling.BICUBIC)
    return crop


def run_roi_ocr(page_img_b64: str, bbox: BBox) -> tuple[str | None, float]:
    """Run RapidOCR exclusively on an upscaled micro-crop of the target bbox."""
    crop = crop_bbox_image(page_img_b64, bbox, pad=12, upscale=2)
    ocr = _get_ocr_engine()
    res, _ = ocr(np.array(crop))
    if not res:
        return None, 0.0
    texts = [str(item[1]).strip() for item in res if str(item[1]).strip()]
    confs = [float(item[2]) for item in res if str(item[1]).strip()]
    if not texts:
        return None, 0.0
    return " ".join(texts), round(sum(confs) / len(confs), 4)


def arbitrate_conflicts_with_roi(
    invoice: InvoiceData,
    exceptions: list[ExceptionItem],
    parsed: ParsedDocument,
) -> tuple[InvoiceData, list[ExceptionItem], int]:
    """
    For fields with OCR_VLM_CONFLICT or LOW_OCR_CONFIDENCE, crop the exact bbox at high
    resolution and run a second-pass micro-OCR to provide ROI evidence (and resolve
    conflicts when ROI + arithmetic agree).
    Returns (invoice, updated_exceptions, arbitrated_count).
    """
    target_codes = {"OCR_VLM_CONFLICT", "LOW_OCR_CONFIDENCE"}
    field_map: dict[str, ExtractedField] = {
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date,
        "due_date": invoice.due_date,
        "vendor_name": invoice.vendor_name,
        "customer_name": invoice.customer_name,
        "currency": invoice.currency,
        "subtotal": invoice.subtotal,
        "tax": invoice.tax,
        "total": invoice.total,
    }
    for item in invoice.line_items:
        p = f"line_items[{item.row_index - 1}]"
        field_map[f"{p}.description"] = item.description
        field_map[f"{p}.quantity"] = item.quantity
        field_map[f"{p}.unit_price"] = item.unit_price
        field_map[f"{p}.line_total"] = item.line_total

    arbitrated = 0
    seen_paths: set[str] = set()

    for exc in exceptions:
        if exc.code not in target_codes or exc.field_path in seen_paths:
            continue
        field = field_map.get(exc.field_path)
        if field is None or field.bbox is None:
            continue
        page_num = field.source_page or 1
        b64 = parsed.page_images_b64.get(page_num)
        if not b64:
            continue

        seen_paths.add(exc.field_path)
        roi_text, roi_conf = run_roi_ocr(b64, field.bbox)
        if roi_text is None:
            continue

        arbitrated += 1
        exc.message = f"{exc.message} [ROI Micro-Crop: '{roi_text}' (conf={roi_conf:.2f})]"

        # If numeric conflict and ROI matches OCR value cleanly, adopt OCR value for re-verification
        if exc.code == "OCR_VLM_CONFLICT" and roi_conf >= 0.85:
            roi_num = parse_number(roi_text)
            ocr_num = parse_number(field.ocr_value)
            if roi_num is not None and ocr_num is not None and abs(roi_num - ocr_num) <= 0.01:
                field.value = ocr_num
                if "ROI_ARBITRATED" not in field.flags:
                    field.flags.append("ROI_ARBITRATED")

    return invoice, exceptions, arbitrated
