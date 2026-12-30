from __future__ import annotations

import json
import os
import re
from typing import Any

from .schemas import (
    BBox,
    ExtractedField,
    FieldStatus,
    InvoiceData,
    LineItem,
    PageLayout,
    TextBlock,
)

_CURRENCY_RE = re.compile(r"(USD|EUR|GBP|JPY|CNY|RMB|\$|€|£|¥)")
_AMOUNT_RE = re.compile(r"[-+]?\$?\s*[\d,]+(?:\.\d{1,2})?")
_DATE_RE = re.compile(
    r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})",
    re.IGNORECASE,
)


def parse_number(text: Any) -> float | None:
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    s = str(text).strip()
    if not s:
        return None
    # Strip currency symbols and commas
    cleaned = re.sub(r"[^\d.\-]", "", s)
    if not cleaned or cleaned in {"-", ".", "-."}:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _build_block_index(pages: list[PageLayout]) -> dict[str, TextBlock]:
    idx: dict[str, TextBlock] = {}
    for p in pages:
        for b in p.blocks:
            idx[b.block_id] = b
    return idx


def _make_field_from_blocks(
    value: Any,
    blocks: list[TextBlock],
    vlm_value: str | None = None,
) -> ExtractedField:
    if not blocks:
        return ExtractedField(
            value=value,
            ocr_value=None,
            vlm_value=vlm_value,
            bbox=None,
            source_page=None,
            block_ids=[],
            confidence=0.0,
            status=FieldStatus.UNIDENTIFIED if value is None else FieldStatus.NEEDS_REVIEW,
        )
    ocr_text = " ".join(b.text for b in blocks).strip()
    union_bbox = BBox.union([b.bbox for b in blocks])
    avg_conf = sum(b.ocr_confidence for b in blocks) / len(blocks)
    return ExtractedField(
        value=value,
        ocr_value=ocr_text,
        vlm_value=vlm_value,
        bbox=union_bbox,
        source_page=blocks[0].page,
        block_ids=[b.block_id for b in blocks],
        confidence=round(avg_conf, 4),
        status=FieldStatus.NEEDS_REVIEW,
    )


def _find_value_near_label(
    blocks: list[TextBlock],
    label_patterns: list[str],
    prefer_right: bool = True,
) -> tuple[str | None, list[TextBlock]]:
    """Find a value either inside the same block after ':' or in the nearest block to the right/below."""
    for b in blocks:
        for pat in label_patterns:
            m = re.search(pat, b.text, re.IGNORECASE)
            if not m:
                continue
            after = b.text[m.end() :].strip(" :#\t-")
            if after and len(after) >= 2:
                return after, [b]

            # Otherwise search nearest block to the right on the same page & row, or directly below
            candidates_right = [
                c
                for c in blocks
                if c.block_id != b.block_id
                and c.page == b.page
                and c.bbox.x_min >= b.bbox.x_max - 15
                and abs(c.bbox.center_y - b.bbox.center_y) <= max(10, b.bbox.height * 0.75)
            ]
            if prefer_right and candidates_right:
                best = min(
                    candidates_right,
                    key=lambda c: (abs(c.bbox.center_y - b.bbox.center_y), c.bbox.x_min - b.bbox.x_max),
                )
                return best.text.strip(), [best]

            candidates_below = [
                c
                for c in blocks
                if c.block_id != b.block_id
                and c.page == b.page
                and c.bbox.y_min >= b.bbox.y_max - 5
                and c.bbox.y_min - b.bbox.y_max <= 45
                and abs(c.bbox.center_x - b.bbox.center_x) <= 120
            ]
            if candidates_below:
                best = min(candidates_below, key=lambda c: c.bbox.y_min - b.bbox.y_max)
                return best.text.strip(), [best]
    return None, []


def _extract_line_items_heuristic(pages: list[PageLayout]) -> list[LineItem]:
    """
    Detect table header row, infer column x-centers, and extract line items
    across one or more pages (supporting multi-page table continuation).
    """
    if not pages:
        return []

    header_keywords = {
        "description": ["description", "item", "service", "product", "particulars"],
        "quantity": ["qty", "quantity", "hours", "hrs", "units"],
        "unit_price": ["unit price", "rate", "price", "unit cost"],
        "line_total": ["amount", "total", "line total", "subtotal"],
    }

    def _find_header(blocks: list[TextBlock]) -> tuple[dict[str, float], int] | None:
        hits: dict[str, TextBlock] = {}
        for b in blocks:
            low = b.text.lower().strip()
            for col, kws in header_keywords.items():
                if any(kw == low or kw in low for kw in kws):
                    if 60 <= b.bbox.y_min <= 750 and col not in hits:
                        hits[col] = b
        if "description" not in hits or ("line_total" not in hits and "unit_price" not in hits):
            return None
        hy = sum(b.bbox.center_y for b in hits.values()) / len(hits)
        hits = {k: v for k, v in hits.items() if abs(v.bbox.center_y - hy) <= 35}
        if len(hits) < 2:
            return None
        centers = {k: v.bbox.center_x for k, v in hits.items()}
        bottom = max(v.bbox.y_max for v in hits.values())
        return centers, bottom

    col_centers: dict[str, float] | None = None
    items: list[LineItem] = []

    for page_idx, page in enumerate(pages):
        blocks = page.blocks
        header_info = _find_header(blocks)

        if header_info is not None:
            col_centers, header_bottom = header_info
            start_y = header_bottom + 4
        elif col_centers is not None and page_idx > 0:
            # Continuation page without repeated header
            start_y = 60
        else:
            continue

        # Stop before Subtotal / Tax / Total footer
        stop_y = 940
        for b in blocks:
            if b.bbox.y_min > start_y and re.search(
                r"\b(subtotal|sub-total|tax|vat|total due|amount due|grand total)\b",
                b.text,
                re.IGNORECASE,
            ):
                stop_y = min(stop_y, b.bbox.y_min - 5)

        body_blocks = [
            b
            for b in blocks
            if start_y <= b.bbox.y_min <= stop_y
            and b.bbox.x_min >= 20
            and b.bbox.x_max <= 980
            and not re.match(r"^page\s+\d+", b.text.strip(), re.IGNORECASE)
        ]
        if not body_blocks:
            continue

        body_blocks.sort(key=lambda b: (b.bbox.center_y, b.bbox.x_min))
        rows: list[list[TextBlock]] = []
        for b in body_blocks:
            if not rows:
                rows.append([b])
                continue
            row_y = sum(x.bbox.center_y for x in rows[-1]) / len(rows[-1])
            if abs(b.bbox.center_y - row_y) <= 22:
                rows[-1].append(b)
            else:
                rows.append([b])

        for row in rows:
            row_cols: dict[str, list[TextBlock]] = {
                "description": [],
                "quantity": [],
                "unit_price": [],
                "line_total": [],
            }
            for b in row:
                nearest_col = min(col_centers.keys(), key=lambda c: abs(b.bbox.center_x - col_centers[c]))
                row_cols[nearest_col].append(b)

            if not row_cols["description"] and not row_cols["line_total"]:
                continue

            desc_text = " ".join(b.text for b in row_cols["description"]).strip() or None
            qty_text = " ".join(b.text for b in row_cols["quantity"]).strip() or None
            price_text = " ".join(b.text for b in row_cols["unit_price"]).strip() or None
            total_text = " ".join(b.text for b in row_cols["line_total"]).strip() or None

            # Skip non-item continuation notes (e.g., if all numeric columns are empty)
            if parse_number(total_text) is None and parse_number(price_text) is None:
                continue

            items.append(
                LineItem(
                    row_index=len(items) + 1,
                    description=_make_field_from_blocks(desc_text, row_cols["description"]),
                    quantity=_make_field_from_blocks(parse_number(qty_text), row_cols["quantity"]),
                    unit_price=_make_field_from_blocks(parse_number(price_text), row_cols["unit_price"]),
                    line_total=_make_field_from_blocks(parse_number(total_text), row_cols["line_total"]),
                )
            )
    return items


def _extract_line_items_from_grid(pages: list[PageLayout]) -> list[LineItem]:
    """
    Extract line items from physical vector-grid cells (reconstructed from PDF drawings).
    Handles multi-line descriptions inside a single cell without row-splitting errors.
    """
    block_idx = _build_block_index(pages)
    header_keywords = {
        "description": ["description", "item", "service", "product", "particulars"],
        "quantity": ["qty", "quantity", "hours", "hrs", "units"],
        "unit_price": ["unit price", "rate", "price", "unit cost"],
        "line_total": ["amount", "total", "line total", "subtotal"],
    }

    items: list[LineItem] = []
    for page in pages:
        if not page.grid_cells:
            continue
        rows_map: dict[int, dict[int, object]] = {}
        for cell in page.grid_cells:
            rows_map.setdefault(cell.row, {})[cell.col] = cell

        col_map: dict[str, int] = {}
        header_row: int | None = None
        for r_idx in sorted(rows_map.keys()):
            row_cells = rows_map[r_idx]
            hits: dict[str, int] = {}
            for c_idx, cell in row_cells.items():
                low = cell.text.lower().strip()
                for field_name, kws in header_keywords.items():
                    if any(kw == low or kw in low for kw in kws) and field_name not in hits:
                        hits[field_name] = c_idx
            if "description" in hits and ("line_total" in hits or "unit_price" in hits):
                col_map = hits
                header_row = r_idx
                break

        if header_row is None:
            continue

        for r_idx in sorted(rows_map.keys()):
            if r_idx <= header_row:
                continue
            row_cells = rows_map[r_idx]

            def _cell_field(col_name: str, numeric: bool = False) -> ExtractedField:
                c_idx = col_map.get(col_name)
                if c_idx is None or c_idx not in row_cells:
                    return ExtractedField()
                cell = row_cells[c_idx]
                blks = [block_idx[bid] for bid in cell.block_ids if bid in block_idx]
                val = parse_number(cell.text) if numeric else (cell.text.strip() or None)
                if not blks:
                    return ExtractedField(
                        value=val,
                        ocr_value=cell.text.strip() or None,
                        bbox=cell.bbox,
                        source_page=page.page,
                        confidence=1.0 if not page.is_scanned else 0.9,
                        status=FieldStatus.UNIDENTIFIED if val is None else FieldStatus.NEEDS_REVIEW,
                    )
                return _make_field_from_blocks(val, blks)

            desc_f = _cell_field("description")
            qty_f = _cell_field("quantity", numeric=True)
            price_f = _cell_field("unit_price", numeric=True)
            tot_f = _cell_field("line_total", numeric=True)

            if desc_f.value is None and tot_f.value is None:
                continue
            if tot_f.value is None and price_f.value is None:
                continue

            items.append(
                LineItem(
                    row_index=len(items) + 1,
                    description=desc_f,
                    quantity=qty_f,
                    unit_price=price_f,
                    line_total=tot_f,
                )
            )
    return items


def extract_heuristic(pages: list[PageLayout]) -> InvoiceData:
    """Layout-aware OCR/native-text heuristic extractor (works 100% offline)."""
    all_blocks = [b for p in pages for b in p.blocks]
    first_page_blocks = pages[0].blocks if pages else []

    inv_num, inv_num_blk = _find_value_near_label(
        first_page_blocks, [r"invoice\s*(?:no\.?|number|#)", r"inv\s*#"]
    )
    inv_date, inv_date_blk = _find_value_near_label(
        first_page_blocks, [r"invoice\s*date", r"\bdate\b"]
    )
    due_date, due_date_blk = _find_value_near_label(
        first_page_blocks, [r"due\s*date", r"payment\s*due"]
    )
    customer, customer_blk = _find_value_near_label(
        first_page_blocks, [r"bill\s*to", r"customer", r"client"], prefer_right=False
    )

    # Vendor name: prefer largest/boldest prominent block near the top of page 1 (not "INVOICE")
    vendor_blk: list[TextBlock] = []
    vendor_val: str | None = None
    top_candidates = [
        b
        for b in first_page_blocks
        if b.bbox.y_min < 220
        and len(b.text.strip()) >= 3
        and b.text.strip().lower() not in {"invoice", "tax invoice", "receipt"}
    ]
    if top_candidates:
        best_vendor = max(
            top_candidates,
            key=lambda x: (
                x.font_size or 10.0,
                1 if x.is_bold else 0,
                -x.bbox.y_min,
                -x.bbox.x_min,
            ),
        )
        vendor_val = best_vendor.text.strip()
        vendor_blk = [best_vendor]

    # Totals (search bottom half or all blocks)
    subtotal_raw, subtotal_blk = _find_value_near_label(
        all_blocks, [r"\bsubtotal\b", r"\bsub-total\b"]
    )
    tax_raw, tax_blk = _find_value_near_label(all_blocks, [r"\btax\b", r"\bvat\b", r"\bgst\b"])
    total_raw, total_blk = _find_value_near_label(
        all_blocks, [r"grand\s*total", r"total\s*due", r"amount\s*due", r"\btotal\b"]
    )

    # Currency detection
    currency_val: str | None = None
    currency_blk: list[TextBlock] = []
    for b in total_blk + all_blocks:
        m = _CURRENCY_RE.search(b.text)
        if m:
            sym = m.group(1)
            currency_val = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}.get(sym, sym)
            currency_blk = [b]
            break

    # Prefer vector-grid extraction when bordered cells are available, else fallback to heuristic
    line_items = _extract_line_items_from_grid(pages) or _extract_line_items_heuristic(pages)

    return InvoiceData(
        invoice_number=_make_field_from_blocks(inv_num, inv_num_blk),
        invoice_date=_make_field_from_blocks(inv_date, inv_date_blk),
        due_date=_make_field_from_blocks(due_date, due_date_blk),
        vendor_name=_make_field_from_blocks(vendor_val, vendor_blk),
        customer_name=_make_field_from_blocks(customer, customer_blk),
        currency=_make_field_from_blocks(currency_val, currency_blk),
        subtotal=_make_field_from_blocks(parse_number(subtotal_raw), subtotal_blk),
        tax=_make_field_from_blocks(parse_number(tax_raw), tax_blk),
        total=_make_field_from_blocks(parse_number(total_raw), total_blk),
        line_items=line_items,
    )


def _call_vlm_openai_compatible(
    pages: list[PageLayout],
    page_images_b64: dict[int, str],
    api_key: str,
    base_url: str | None,
    model: str,
) -> dict[str, Any]:
    """Call an OpenAI-compatible VLM with both page images and indexed layout blocks."""
    from openai import OpenAI

    client = OpenAI(api_key=api_key, base_url=base_url)

    blocks_summary = []
    for p in pages:
        for b in p.blocks:
            blocks_summary.append(
                f"{b.block_id} (p{b.page} {b.bbox.as_list()}): {json.dumps(b.text, ensure_ascii=False)}"
            )

    prompt = (
        "You are a precision invoice extraction engine. "
        "Below are the page image(s) and the indexed text blocks with normalized [x_min, y_min, x_max, y_max] "
        "(0-1000) coordinates.\n"
        "Extract the invoice into JSON. For EVERY field, return an object "
        '{"value": <extracted value or null>, "block_ids": [<matching block_ids from the list>]}.\n'
        "Rules:\n"
        "1. Read the image directly for visual truth, and ground every value to the matching block_ids.\n"
        "2. Do NOT guess missing values; use null and [] if not present.\n"
        "3. Numeric fields (quantity, unit_price, line_total, subtotal, tax, total) must be plain numbers.\n"
        "Return ONLY valid JSON matching:\n"
        "{\n"
        '  "invoice_number": {"value": str|null, "block_ids": [str]},\n'
        '  "invoice_date": {"value": str|null, "block_ids": [str]},\n'
        '  "due_date": {"value": str|null, "block_ids": [str]},\n'
        '  "vendor_name": {"value": str|null, "block_ids": [str]},\n'
        '  "customer_name": {"value": str|null, "block_ids": [str]},\n'
        '  "currency": {"value": str|null, "block_ids": [str]},\n'
        '  "subtotal": {"value": float|null, "block_ids": [str]},\n'
        '  "tax": {"value": float|null, "block_ids": [str]},\n'
        '  "total": {"value": float|null, "block_ids": [str]},\n'
        '  "line_items": [\n'
        "    {\n"
        '      "description": {"value": str|null, "block_ids": [str]},\n'
        '      "quantity": {"value": float|null, "block_ids": [str]},\n'
        '      "unit_price": {"value": float|null, "block_ids": [str]},\n'
        '      "line_total": {"value": float|null, "block_ids": [str]}\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        "Indexed Layout Blocks:\n" + "\n".join(blocks_summary[:250])
    )

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for p in pages:
        b64 = page_images_b64.get(p.page)
        if b64:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64}", "detail": "high"},
                }
            )

    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": content}],
        response_format={"type": "json_object"},
        temperature=0.0,
    )
    raw = resp.choices[0].message.content or "{}"
    return json.loads(raw)


def merge_vlm_payload(
    pages: list[PageLayout],
    vlm_payload: dict[str, Any],
) -> InvoiceData:
    """Convert a VLM JSON payload (with block_ids) into grounded InvoiceData."""
    block_idx = _build_block_index(pages)

    def _to_field(node: Any, numeric: bool = False) -> ExtractedField:
        if not isinstance(node, dict):
            return ExtractedField()
        val = node.get("value")
        vlm_str = None if val is None else str(val)
        if numeric:
            val = parse_number(val)
        bids = [bid for bid in (node.get("block_ids") or []) if bid in block_idx]
        blocks = [block_idx[bid] for bid in bids]
        return _make_field_from_blocks(val, blocks, vlm_value=vlm_str)

    items: list[LineItem] = []
    for idx, raw_item in enumerate(vlm_payload.get("line_items") or [], start=1):
        if not isinstance(raw_item, dict):
            continue
        items.append(
            LineItem(
                row_index=idx,
                description=_to_field(raw_item.get("description")),
                quantity=_to_field(raw_item.get("quantity"), numeric=True),
                unit_price=_to_field(raw_item.get("unit_price"), numeric=True),
                line_total=_to_field(raw_item.get("line_total"), numeric=True),
            )
        )

    return InvoiceData(
        invoice_number=_to_field(vlm_payload.get("invoice_number")),
        invoice_date=_to_field(vlm_payload.get("invoice_date")),
        due_date=_to_field(vlm_payload.get("due_date")),
        vendor_name=_to_field(vlm_payload.get("vendor_name")),
        customer_name=_to_field(vlm_payload.get("customer_name")),
        currency=_to_field(vlm_payload.get("currency")),
        subtotal=_to_field(vlm_payload.get("subtotal"), numeric=True),
        tax=_to_field(vlm_payload.get("tax"), numeric=True),
        total=_to_field(vlm_payload.get("total"), numeric=True),
        line_items=items,
    )


def extract_invoice_dual_path(
    pages: list[PageLayout],
    page_images_b64: dict[int, str],
    vlm_api_key: str | None = None,
    vlm_base_url: str | None = None,
    vlm_model: str | None = None,
    vlm_override_payload: dict[str, Any] | None = None,
) -> InvoiceData:
    """
    Run dual-path extraction:
    - Always runs the layout-aware OCR/native-text heuristic path.
    - If VLM credentials (or vlm_override_payload for testing) are available, runs VLM with
      block_id grounding and merges both paths so the verifier can cross-check them.
    """
    heuristic_data = extract_heuristic(pages)

    api_key = vlm_api_key or os.getenv("VLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    base_url = vlm_base_url or os.getenv("VLM_BASE_URL")
    model = vlm_model or os.getenv("VLM_MODEL", "gpt-4o-mini")

    if vlm_override_payload is not None:
        vlm_data = merge_vlm_payload(pages, vlm_override_payload)
    elif api_key:
        payload = _call_vlm_openai_compatible(pages, page_images_b64, api_key, base_url, model)
        vlm_data = merge_vlm_payload(pages, payload)
    else:
        return heuristic_data

    # Combine: VLM provides semantic structure + vlm_value; if heuristic found a value for a
    # scalar field where VLM returned None, attach heuristic as fallback with a flag.
    scalar_names = [
        "invoice_number",
        "invoice_date",
        "due_date",
        "vendor_name",
        "customer_name",
        "currency",
        "subtotal",
        "tax",
        "total",
    ]
    for name in scalar_names:
        v_field: ExtractedField = getattr(vlm_data, name)
        h_field: ExtractedField = getattr(heuristic_data, name)
        if v_field.value is None and h_field.value is not None:
            h_field.flags.append("VLM_MISSED_HEURISTIC_RECOVERED")
            setattr(vlm_data, name, h_field)

    if not vlm_data.line_items and heuristic_data.line_items:
        vlm_data.line_items = heuristic_data.line_items

    return vlm_data
