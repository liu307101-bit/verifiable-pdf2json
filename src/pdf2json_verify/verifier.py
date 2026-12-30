from __future__ import annotations

import re
import statistics

from .extractor import parse_number
from .schemas import (
    ExceptionItem,
    ExtractedField,
    ExtractionSummary,
    FieldStatus,
    InvoiceData,
)

CRITICAL_FIELDS = {"invoice_number", "total"}


def _norm_str(s: str | None) -> str:
    if not s:
        return ""
    return re.sub(r"[\s:,\-#]+", "", s).lower()


def _iter_all_fields(invoice: InvoiceData) -> list[tuple[str, ExtractedField]]:
    fields: list[tuple[str, ExtractedField]] = [
        ("invoice_number", invoice.invoice_number),
        ("invoice_date", invoice.invoice_date),
        ("due_date", invoice.due_date),
        ("vendor_name", invoice.vendor_name),
        ("customer_name", invoice.customer_name),
        ("currency", invoice.currency),
        ("subtotal", invoice.subtotal),
        ("tax", invoice.tax),
        ("total", invoice.total),
    ]
    for item in invoice.line_items:
        prefix = f"line_items[{item.row_index - 1}]"
        fields.extend(
            [
                (f"{prefix}.description", item.description),
                (f"{prefix}.quantity", item.quantity),
                (f"{prefix}.unit_price", item.unit_price),
                (f"{prefix}.line_total", item.line_total),
            ]
        )
    return fields


def _add_flag(
    field: ExtractedField,
    field_path: str,
    code: str,
    message: str,
    severity: str,
    exceptions: list[ExceptionItem],
) -> None:
    if code not in field.flags:
        field.flags.append(code)
    exceptions.append(
        ExceptionItem(
            field_path=field_path,
            severity="error" if severity == "error" else "warning",
            code=code,
            message=message,
            source_page=field.source_page,
            bbox=field.bbox,
        )
    )


def verify_invoice(invoice: InvoiceData) -> tuple[InvoiceData, list[ExceptionItem], ExtractionSummary]:
    """
    Run grounding, dual-path OCR/VLM conflict, spatial layout, and accounting math checks.
    Updates each field's status/flags in-place and returns (invoice, exceptions, summary).
    """
    exceptions: list[ExceptionItem] = []
    checks_passed: list[str] = []
    checks_failed: list[str] = []

    numeric_fields = {"subtotal", "tax", "total", "quantity", "unit_price", "line_total"}
    all_fields = _iter_all_fields(invoice)

    # 1. Grounding, OCR-vs-VLM conflict, margin noise, and low-confidence checks
    ungrounded_count = 0
    conflict_count = 0

    for path, field in all_fields:
        leaf_name = path.split(".")[-1]
        if field.value is None:
            field.status = FieldStatus.UNIDENTIFIED
            if leaf_name in CRITICAL_FIELDS:
                _add_flag(
                    field,
                    path,
                    "MISSING_CRITICAL_FIELD",
                    f"Critical field '{path}' could not be identified.",
                    "warning",
                    exceptions,
                )
            continue

        # Grounding check
        if field.bbox is None or not field.block_ids:
            ungrounded_count += 1
            _add_flag(
                field,
                path,
                "UNGROUNDED_HALLUCINATION",
                f"Value '{field.value}' has no bounding-box grounding on the page.",
                "error",
                exceptions,
            )

        # Page margin noise check
        if field.bbox is not None and (
            field.bbox.x_min < 10
            or field.bbox.x_max > 990
            or field.bbox.y_min < 10
            or field.bbox.y_max > 990
        ):
            _add_flag(
                field,
                path,
                "MARGIN_NOISE_SUSPECT",
                f"Field '{path}' lies in the outer 1% page margin {field.bbox.as_list()}.",
                "warning",
                exceptions,
            )

        # Dual-path OCR vs VLM conflict check
        if field.vlm_value is not None and field.ocr_value is not None:
            if leaf_name in numeric_fields:
                v_num = parse_number(field.vlm_value)
                o_num = parse_number(field.ocr_value)
                if v_num is not None and o_num is not None and abs(v_num - o_num) > 0.01:
                    conflict_count += 1
                    _add_flag(
                        field,
                        path,
                        "OCR_VLM_CONFLICT",
                        f"VLM ({field.vlm_value}) disagrees with OCR/text ({field.ocr_value}).",
                        "warning",
                        exceptions,
                    )
            else:
                v_norm = _norm_str(field.vlm_value)
                o_norm = _norm_str(field.ocr_value)
                if v_norm and o_norm and v_norm not in o_norm and o_norm not in v_norm:
                    conflict_count += 1
                    _add_flag(
                        field,
                        path,
                        "OCR_VLM_CONFLICT",
                        f"VLM ('{field.vlm_value}') disagrees with OCR/text ('{field.ocr_value}').",
                        "warning",
                        exceptions,
                    )

        # OCR confidence threshold
        if field.confidence < 0.85:
            _add_flag(
                field,
                path,
                "LOW_OCR_CONFIDENCE",
                f"OCR confidence {field.confidence:.2f} is below 0.85 threshold.",
                "warning",
                exceptions,
            )

    if ungrounded_count == 0:
        checks_passed.append("grounding_check")
    else:
        checks_failed.append("grounding_check")

    if conflict_count == 0:
        checks_passed.append("dual_path_consistency")
    else:
        checks_failed.append("dual_path_consistency")

    # 2. Spatial checks across line items (column x-alignment + row y-spacing)
    if len(invoice.line_items) >= 2:
        col_align_ok = True
        for col_name in ("quantity", "unit_price", "line_total"):
            col_cells = [
                (f"line_items[{item.row_index - 1}].{col_name}", getattr(item, col_name))
                for item in invoice.line_items
                if getattr(item, col_name).bbox is not None
            ]
            if len(col_cells) >= 2:
                x_rights = [c[1].bbox.x_max for c in col_cells]
                med_x = statistics.median(x_rights)
                for c_path, c_field in col_cells:
                    if abs(c_field.bbox.x_max - med_x) > 45:
                        col_align_ok = False
                        _add_flag(
                            c_field,
                            c_path,
                            "COLUMN_MISALIGNMENT",
                            f"Cell right-edge x={c_field.bbox.x_max} deviates from column median x={med_x:.0f}.",
                            "warning",
                            exceptions,
                        )
        if col_align_ok:
            checks_passed.append("spatial_column_alignment")
        else:
            checks_failed.append("spatial_column_alignment")

    if len(invoice.line_items) >= 3:
        dated_rows = [
            (item, item.description.source_page or 1, item.description.bbox.center_y)
            for item in invoice.line_items
            if item.description.bbox is not None
        ]
        same_page_gaps = [
            (dated_rows[i + 1][0], dated_rows[i + 1][2] - dated_rows[i][2])
            for i in range(len(dated_rows) - 1)
            if dated_rows[i][1] == dated_rows[i + 1][1] and dated_rows[i + 1][2] > dated_rows[i][2]
        ]
        if len(same_page_gaps) >= 2:
            med_gap = statistics.median(g for _, g in same_page_gaps)
            gap_ok = True
            for item, g in same_page_gaps:
                if med_gap > 0 and g > med_gap * 2.2:
                    gap_ok = False
                    _add_flag(
                        item.description,
                        f"line_items[{item.row_index - 1}].description",
                        "ROW_GAP_ANOMALY",
                        f"Vertical gap {g:.1f} before row {item.row_index} exceeds 2.2x median ({med_gap:.1f}); possible missed row.",
                        "warning",
                        exceptions,
                    )
            if gap_ok:
                checks_passed.append("spatial_row_spacing")
            else:
                checks_failed.append("spatial_row_spacing")

    # 3. Deterministic Accounting / Arithmetic Checks
    line_math_ok = True
    computed_subtotal = 0.0
    has_line_totals = False

    for item in invoice.line_items:
        qty = parse_number(item.quantity.value)
        price = parse_number(item.unit_price.value)
        lt = parse_number(item.line_total.value)
        if lt is not None:
            computed_subtotal += lt
            has_line_totals = True
        if qty is not None and price is not None and lt is not None:
            expected = round(qty * price, 2)
            if abs(expected - lt) > 0.02:
                line_math_ok = False
                msg = f"Row {item.row_index} math mismatch: {qty} * {price} = {expected:.2f}, extracted {lt:.2f}."
                _add_flag(
                    item.line_total,
                    f"line_items[{item.row_index - 1}].line_total",
                    "LINE_MATH_MISMATCH",
                    msg,
                    "error",
                    exceptions,
                )

    if invoice.line_items:
        if line_math_ok:
            checks_passed.append("line_item_arithmetic")
        else:
            checks_failed.append("line_item_arithmetic")

    sub_val = parse_number(invoice.subtotal.value)
    if has_line_totals and sub_val is not None:
        if abs(computed_subtotal - sub_val) > 0.05:
            checks_failed.append("subtotal_reconciliation")
            _add_flag(
                invoice.subtotal,
                "subtotal",
                "SUBTOTAL_MISMATCH",
                f"Sum of line items ({computed_subtotal:.2f}) != extracted subtotal ({sub_val:.2f}).",
                "error",
                exceptions,
            )
        else:
            checks_passed.append("subtotal_reconciliation")

    tot_val = parse_number(invoice.total.value)
    tax_val = parse_number(invoice.tax.value) or 0.0
    if sub_val is not None and tot_val is not None:
        expected_total = round(sub_val + tax_val, 2)
        if abs(expected_total - tot_val) > 0.05:
            checks_failed.append("grand_total_reconciliation")
            _add_flag(
                invoice.total,
                "total",
                "TOTAL_MISMATCH",
                f"Subtotal ({sub_val:.2f}) + Tax ({tax_val:.2f}) = {expected_total:.2f} != extracted total ({tot_val:.2f}).",
                "error",
                exceptions,
            )
        else:
            checks_passed.append("grand_total_reconciliation")

    # 4. Final per-field status & summary
    auto_ok = 0
    review_cnt = 0
    unid_cnt = 0

    for _, field in all_fields:
        if field.value is None:
            field.status = FieldStatus.UNIDENTIFIED
            unid_cnt += 1
        elif field.flags:
            field.status = FieldStatus.NEEDS_REVIEW
            review_cnt += 1
        else:
            field.status = FieldStatus.AUTO_VERIFIED
            auto_ok += 1

    total_fields = len(all_fields)
    non_empty = auto_ok + review_cnt
    auto_pass_rate = round((auto_ok / non_empty) if non_empty > 0 else 0.0, 4)

    overall_status = (
        "AUTO_VERIFIED" if (review_cnt == 0 and not checks_failed and not exceptions) else "NEEDS_REVIEW"
    )

    summary = ExtractionSummary(
        overall_status=overall_status,
        total_fields=total_fields,
        auto_verified_fields=auto_ok,
        review_required_fields=review_cnt,
        unidentified_fields=unid_cnt,
        auto_pass_rate=auto_pass_rate,
        checks_passed=checks_passed,
        checks_failed=checks_failed,
    )
    return invoice, exceptions, summary
