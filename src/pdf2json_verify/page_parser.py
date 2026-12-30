from __future__ import annotations

import base64
import io
from dataclasses import dataclass

import pymupdf as fitz
from PIL import Image

from .schemas import BBox, PageLayout, TextBlock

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


def _group_native_words_into_cells(
    words: list[tuple],
    page_num: int,
    page_width: float,
    page_height: float,
) -> list[TextBlock]:
    """
    Group PyMuPDF words into cell/phrase-level blocks.
    Words on the same (block_no, line_no) are merged unless there is a wide horizontal gap
    (e.g. between table columns), keeping each table cell as its own grounded TextBlock.
    """
    if not words:
        return []

    # PyMuPDF word tuple: (x0, y0, x1, y1, word, block_no, line_no, word_no)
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
        blocks.append(
            TextBlock(
                block_id=f"P{page_num}_B{idx}",
                page=page_num,
                text=text,
                bbox=_normalize_box(x0, y0, x1, y1, page_width, page_height),
                ocr_confidence=1.0,
                source="native_pdf",
            )
        )
    return blocks


@dataclass
class ParsedDocument:
    pages: list[PageLayout]
    page_images_b64: dict[int, str]


def parse_pdf(pdf_path: str, dpi: int = 200, force_ocr: bool = False) -> ParsedDocument:
    """
    Parse a PDF into normalized 0..1000 layout blocks + rendered page images.
    Automatically routes each page between native text extraction and OCR.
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
        # Treat as native text page if there are at least 5 words in the text layer
        if len(words) >= 5:
            is_scanned = False
            blocks = _group_native_words_into_cells(
                words,
                page_num=page_num,
                page_width=page.rect.width,
                page_height=page.rect.height,
            )
        else:
            is_scanned = True
            ocr = _get_ocr_engine()
            import numpy as np

            ocr_res, _ = ocr(np.array(img))
            blocks = []
            if ocr_res:
                # Sort top-to-bottom, left-to-right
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

        pages.append(
            PageLayout(
                page=page_num,
                width_px=pix.width,
                height_px=pix.height,
                dpi=dpi,
                is_scanned=is_scanned,
                blocks=blocks,
            )
        )

    doc.close()
    return ParsedDocument(pages=pages, page_images_b64=page_images_b64)
