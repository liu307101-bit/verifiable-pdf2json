from __future__ import annotations

import base64
import io
from dataclasses import dataclass

import pymupdf as fitz
from PIL import Image

from .schemas import BBox, GridCell, PageLayout, TextBlock

_OCR_ENGINE = None


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _clamp_norm(val: float) -> int:
    return max(0, min(1000, int(round(val))))


def _normalize_box(x0: float, y0: float, x1: float, y1: float, width: float, height: float) -> BBox:
    if width <= 0 or height <= 0:
        return BBox(x_min=0, y_min=0, x_max=0, y_max=0)
    nx0 = _clamp_norm((x0 / width) * 1000.0)
    ny0 = _clamp_norm((y0 / height) * 1000.0)
    nx1 = _clamp_norm((x1 / width) * 1000.0)
    ny1 = _clamp_norm((y1 / height) * 1000.0)
    return BBox(
        x_min=min(nx0, nx1),
        y_min=min(ny0, ny1),
        x_max=max(nx0, nx1),
        y_max=max(ny0, ny1),
    )


def _compute_garbled_ratio(texts: list[str]) -> float:
    """Detect broken ToUnicode CMap / garbled glyphs (U+FFFD, control chars, PUA, or placeholder glyphs)."""
    joined = "".join(texts)
    non_ws = [ch for ch in joined if not ch.isspace()]
    if not non_ws:
        return 0.0
    if not any(ch.isalnum() for ch in non_ws):
        return 1.0
    bad = 0
    for ch in non_ws:
        cp = ord(ch)
        if ch in {"\ufffd", "·"} or (cp < 32) or (0xE000 <= cp <= 0xF8FF):
            bad += 1
    return round(bad / len(non_ws), 4)


def _extract_span_styles(page: fitz.Page) -> list[tuple[fitz.Rect, float, bool]]:
    """Read font size and bold flags directly from PyMuPDF's internal span dictionary."""
    styles: list[tuple[fitz.Rect, float, bool]] = []
    try:
        raw = page.get_text("dict")
    except Exception:
        return styles
    for blk in raw.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for line in blk.get("lines", []):
            for span in line.get("spans", []):
                bbox = span.get("bbox")
                if not bbox:
                    continue
                size = float(span.get("size", 10.0))
                flags = int(span.get("flags", 0))
                font_name = str(span.get("font", "")).lower()
                is_bold = bool(flags & 16) or ("bold" in font_name) or ("black" in font_name)
                styles.append((fitz.Rect(bbox), size, is_bold))
    return styles


def _match_style(
    x0: float, y0: float, x1: float, y1: float, styles: list[tuple[fitz.Rect, float, bool]]
) -> tuple[float | None, bool]:
    if not styles:
        return None, False
    cx = (x0 + x1) / 2.0
    cy = (y0 + y1) / 2.0
    for rect, size, is_bold in styles:
        if rect.x0 - 2 <= cx <= rect.x1 + 2 and rect.y0 - 2 <= cy <= rect.y1 + 2:
            return round(size, 1), is_bold
    return None, False


def _cluster_coords(vals: list[float], tol: float = 4.0) -> list[float]:
    if not vals:
        return []
    s = sorted(vals)
    clusters: list[list[float]] = [[s[0]]]
    for v in s[1:]:
        if v - clusters[-1][-1] <= tol:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    return [sum(c) / len(c) for c in clusters]


def _extract_vector_grid_cells(
    page: fitz.Page,
    blocks: list[TextBlock],
) -> list[GridCell]:
    """
    Reconstruct physical table cells directly from PDF vector lines & rectangles
    (page.get_drawings()), then snap TextBlocks into their enclosing cells.
    """
    drawings = page.get_drawings()
    if not drawings:
        return []

    pw, ph = page.rect.width, page.rect.height
    if pw <= 0 or ph <= 0:
        return []

    h_ys: list[float] = []
    v_xs: list[float] = []

    for d in drawings:
        for item in d.get("items", []):
            kind = item[0]
            if kind == "l":
                p1, p2 = item[1], item[2]
                if abs(p1.y - p2.y) <= 1.5 and abs(p1.x - p2.x) >= 25:
                    h_ys.append((p1.y + p2.y) / 2.0)
                elif abs(p1.x - p2.x) <= 1.5 and abs(p1.y - p2.y) >= 15:
                    v_xs.append((p1.x + p2.x) / 2.0)
            elif kind == "re":
                r = item[1]
                if r.width >= 20 and r.height >= 12:
                    h_ys.extend([r.y0, r.y1])
                    v_xs.extend([r.x0, r.x1])

    rows_y = _cluster_coords(h_ys, tol=4.0)
    cols_x = _cluster_coords(v_xs, tol=4.0)

    # Need at least 2 rows (3 horizontal lines) and 2 columns (3 vertical lines) for a grid
    if len(rows_y) < 3 or len(cols_x) < 3:
        return []

    cells: list[GridCell] = []
    for r_idx in range(len(rows_y) - 1):
        y0, y1 = rows_y[r_idx], rows_y[r_idx + 1]
        if y1 - y0 < 10:
            continue
        for c_idx in range(len(cols_x) - 1):
            x0, x1 = cols_x[c_idx], cols_x[c_idx + 1]
            if x1 - x0 < 15:
                continue
            cell_bbox = _normalize_box(x0, y0, x1, y1, pw, ph)
            inside = [
                b
                for b in blocks
                if cell_bbox.x_min - 2 <= b.bbox.center_x <= cell_bbox.x_max + 2
                and cell_bbox.y_min - 2 <= b.bbox.center_y <= cell_bbox.y_max + 2
            ]
            inside.sort(key=lambda b: (b.bbox.y_min, b.bbox.x_min))
            cell_text = " ".join(b.text for b in inside).strip()
            cells.append(
                GridCell(
                    row=r_idx,
                    col=c_idx,
                    bbox=cell_bbox,
                    text=cell_text,
                    block_ids=[b.block_id for b in inside],
                )
            )
    return cells


def _group_native_words_into_cells(
    words: list[tuple],
    page_num: int,
    page_width: float,
    page_height: float,
    styles: list[tuple[fitz.Rect, float, bool]],
) -> list[TextBlock]:
    """
    Group PyMuPDF words into cell/phrase-level blocks with font size and bold metadata.
    """
    if not words:
        return []

    sorted_words = sorted(words, key=lambda w: (w[5], w[6], w[0]))

    groups: list[list[tuple]] = []
    current: list[tuple] = []

    for w in sorted_words:
        if not current:
            current.append(w)
            continue
        prev = current[-1]
        same_line = (w[5] == prev[5] and w[6] == prev[6]) or (
            abs(w[1] - prev[1]) < max(4.0, (prev[3] - prev[1]) * 0.45)
            and abs(w[3] - prev[3]) < max(4.0, (prev[3] - prev[1]) * 0.45)
        )
        line_h = max(6.0, prev[3] - prev[1])
        gap = w[0] - prev[2]
        if same_line and 0 <= gap <= line_h * 1.4:
            current.append(w)
        else:
            groups.append(current)
            current = [w]

    if current:
        groups.append(current)

    blocks: list[TextBlock] = []
    for idx, grp in enumerate(groups):
        text = " ".join(item[4] for item in grp).strip()
        if not text:
            continue
        x0 = min(item[0] for item in grp)
        y0 = min(item[1] for item in grp)
        x1 = max(item[2] for item in grp)
        y1 = max(item[3] for item in grp)
        font_size, is_bold = _match_style(x0, y0, x1, y1, styles)
        blocks.append(
            TextBlock(
                block_id=f"P{page_num}_B{idx}",
                page=page_num,
                text=text,
                bbox=_normalize_box(x0, y0, x1, y1, page_width, page_height),
                ocr_confidence=1.0,
                source="native_pdf",
                font_size=font_size,
                is_bold=is_bold,
            )
        )
    return blocks


@dataclass
class ParsedDocument:
    pages: list[PageLayout]
    page_images_b64: dict[int, str]


def parse_pdf(pdf_path: str, dpi: int = 200, force_ocr: bool = False) -> ParsedDocument:
    """
    Parse a PDF into normalized 0..1000 layout blocks, vector grid cells, and rendered page images.
    Includes CMap integrity guard: auto-falls back to OCR if native text is garbled.
    """
    doc = fitz.open(pdf_path)
    pages: list[PageLayout] = []
    page_images_b64: dict[int, str] = {}

    zoom = dpi / 72.0
    matrix = fitz.Matrix(zoom, zoom)

    for page_idx in range(len(doc)):
        page_num = page_idx + 1
        page = doc[page_idx]
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        page_images_b64[page_num] = base64.b64encode(buf.getvalue()).decode("ascii")

        words = [] if force_ocr else page.get_text("words")
        garbled_ratio = _compute_garbled_ratio([w[4] for w in words]) if words else 0.0
        fallback_reason: str | None = None

        use_native = len(words) >= 5 and garbled_ratio <= 0.05
        if len(words) >= 5 and garbled_ratio > 0.05:
            fallback_reason = "CMAP_CORRUPTED_FALLBACK_OCR"

        if use_native:
            is_scanned = False
            styles = _extract_span_styles(page)
            blocks = _group_native_words_into_cells(
                words,
                page_num=page_num,
                page_width=page.rect.width,
                page_height=page.rect.height,
                styles=styles,
            )
        else:
            is_scanned = True
            ocr = _get_ocr_engine()
            import numpy as np

            ocr_res, _ = ocr(np.array(img))
            blocks = []
            if ocr_res:
                def _sort_key(item):
                    box = item[0]
                    ys = [p[1] for p in box]
                    xs = [p[0] for p in box]
                    return (round(min(ys) / 10.0), min(xs))

                for idx, item in enumerate(sorted(ocr_res, key=_sort_key)):
                    quad, text, conf = item[0], str(item[1]).strip(), float(item[2])
                    if not text:
                        continue
                    xs = [p[0] for p in quad]
                    ys = [p[1] for p in quad]
                    blocks.append(
                        TextBlock(
                            block_id=f"P{page_num}_B{idx}",
                            page=page_num,
                            text=text,
                            bbox=_normalize_box(
                                min(xs), min(ys), max(xs), max(ys), pix.width, pix.height
                            ),
                            ocr_confidence=round(max(0.0, min(1.0, conf)), 4),
                            source="ocr",
                        )
                    )

        grid_cells = _extract_vector_grid_cells(page, blocks)

        pages.append(
            PageLayout(
                page=page_num,
                width_px=pix.width,
                height_px=pix.height,
                dpi=dpi,
                is_scanned=is_scanned,
                cmap_garbled_ratio=garbled_ratio,
                fallback_reason=fallback_reason,
                blocks=blocks,
                grid_cells=grid_cells,
            )
        )

    doc.close()
    return ParsedDocument(pages=pages, page_images_b64=page_images_b64)
