from __future__ import annotations

import html
import json

from .page_parser import ParsedDocument
from .schemas import ExtractionResult, FieldStatus


def render_review_html(result: ExtractionResult, parsed: ParsedDocument) -> str:
    """
    Generate a self-contained interactive HTML review UI:
    - Left: PDF page image(s) with color-coded 0..1000 bounding-box overlays
    - Right: Audit summary, clickable Exceptions Queue, Extracted Fields, and JSON view
    """
    error_paths = {e.field_path for e in result.exceptions if e.severity == "error"}

    # Collect overlay items for JS + HTML
    field_rows: list[dict] = []

    def _add_row(path: str, field):
        if field.value is None and not field.flags:
            return
        if path in error_paths or "UNGROUNDED_HALLUCINATION" in field.flags:
            color = "red"
        elif field.status == FieldStatus.AUTO_VERIFIED:
            color = "green"
        else:
            color = "amber"
        field_rows.append(
            {
                "path": path,
                "value": field.value,
                "ocr_value": field.ocr_value,
                "vlm_value": field.vlm_value,
                "bbox": field.bbox.as_list() if field.bbox else None,
                "page": field.source_page or 1,
                "confidence": field.confidence,
                "status": field.status.value,
                "flags": field.flags,
                "color": color,
            }
        )

    inv = result.invoice
    for name in (
        "invoice_number",
        "invoice_date",
        "due_date",
        "vendor_name",
        "customer_name",
        "currency",
        "subtotal",
        "tax",
        "total",
    ):
        _add_row(name, getattr(inv, name))

    for item in inv.line_items:
        p = f"line_items[{item.row_index - 1}]"
        _add_row(f"{p}.description", item.description)
        _add_row(f"{p}.quantity", item.quantity)
        _add_row(f"{p}.unit_price", item.unit_price)
        _add_row(f"{p}.line_total", item.line_total)

    # Build page HTML
    pages_html = []
    for page in result.pages:
        b64 = parsed.page_images_b64.get(page.page, "")
        boxes_html = []
        for idx, row in enumerate(field_rows):
            if row["page"] == page.page and row["bbox"]:
                x0, y0, x1, y1 = row["bbox"]
                left = x0 / 10.0
                top = y0 / 10.0
                width = max(0.5, (x1 - x0) / 10.0)
                height = max(0.5, (y1 - y0) / 10.0)
                boxes_html.append(
                    f'<div class="bbox bbox-{row["color"]}" data-path="{html.escape(row["path"])}" '
                    f'style="left:{left:.2f}%;top:{top:.2f}%;width:{width:.2f}%;height:{height:.2f}%;" '
                    f'title="{html.escape(row["path"])}: {html.escape(str(row["value"]))}">'
                    f'<span class="bbox-label">{html.escape(row["path"])}</span></div>'
                )

        mode_badge = "OCR (Scanned)" if page.is_scanned else "Native Text Layer"
        pages_html.append(
            f"""
            <div class="page-card">
              <div class="page-header">Page {page.page} &middot; {mode_badge} &middot; {len(page.blocks)} blocks</div>
              <div class="page-canvas" id="page-{page.page}">
                <img src="data:image/png;base64,{b64}" alt="Page {page.page}" />
                {''.join(boxes_html)}
              </div>
            </div>
            """
        )

    exceptions_html = []
    for exc in result.exceptions:
        exceptions_html.append(
            f"""
            <div class="exc-card exc-{exc.severity}" onclick="highlightField('{html.escape(exc.field_path)}')">
              <div class="exc-top">
                <span class="badge badge-{exc.severity}">{html.escape(exc.code)}</span>
                <span class="exc-path">{html.escape(exc.field_path)}</span>
              </div>
              <div class="exc-msg">{html.escape(exc.message)}</div>
            </div>
            """
        )
    if not exceptions_html:
        exceptions_html.append('<div class="empty-ok">All deterministic and dual-path checks passed.</div>')

    rows_html = []
    for r in field_rows:
        flags_str = ", ".join(r["flags"]) if r["flags"] else "OK"
        rows_html.append(
            f"""
            <tr class="field-row" data-path="{html.escape(r['path'])}" onclick="highlightField('{html.escape(r['path'])}')">
              <td><span class="dot dot-{r['color']}"></span><code>{html.escape(r['path'])}</code></td>
              <td><strong>{html.escape(str(r['value']))}</strong></td>
              <td><code>{html.escape(str(r['bbox']))}</code></td>
              <td>{r['confidence']:.2f}</td>
              <td><span class="status-pill status-{r['color']}">{html.escape(flags_str)}</span></td>
            </tr>
            """
        )

    raw_json = html.escape(result.model_dump_json(indent=2))
    s = result.summary
    badge_cls = "ok" if s.overall_status == "AUTO_VERIFIED" else "warn"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Verifiable Extraction Review — {html.escape(result.document_name)}</title>
<style>
  :root {{
    --bg: #0f172a; --panel: #1e293b; --border: #334155; --text: #f1f5f9; --muted: #94a3b8;
    --green: #22c55e; --amber: #f59e0b; --red: #ef4444; --blue: #38bdf8;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); }}
  header {{ display: flex; justify-content: space-between; align-items: center; padding: 14px 20px; border-bottom: 1px solid var(--border); background: #0b1120; }}
  header h1 {{ margin: 0; font-size: 16px; font-weight: 600; }}
  .summary-pill {{ padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; }}
  .summary-pill.ok {{ background: rgba(34,197,94,0.18); color: var(--green); border: 1px solid var(--green); }}
  .summary-pill.warn {{ background: rgba(245,158,11,0.18); color: var(--amber); border: 1px solid var(--amber); }}
  .layout {{ display: grid; grid-template-columns: 1.05fr 1fr; height: calc(100vh - 54px); }}
  .left-pane, .right-pane {{ overflow-y: auto; padding: 16px; }}
  .left-pane {{ border-right: 1px solid var(--border); background: #0b1120; }}
  .page-card {{ margin-bottom: 20px; border: 1px solid var(--border); border-radius: 8px; overflow: hidden; background: #fff; }}
  .page-header {{ background: var(--panel); color: var(--muted); font-size: 12px; padding: 6px 12px; }}
  .page-canvas {{ position: relative; width: 100%; }}
  .page-canvas img {{ display: block; width: 100%; height: auto; }}
  .bbox {{ position: absolute; border: 2px solid; cursor: pointer; transition: all 0.15s ease; }}
  .bbox-green {{ border-color: var(--green); background: rgba(34,197,94,0.10); }}
  .bbox-amber {{ border-color: var(--amber); background: rgba(245,158,11,0.16); }}
  .bbox-red {{ border-color: var(--red); background: rgba(239,68,68,0.20); }}
  .bbox.active {{ border-width: 3px; box-shadow: 0 0 0 3px rgba(56,189,248,0.65); z-index: 20; }}
  .bbox-label {{ display: none; position: absolute; top: -18px; left: 0; background: #0f172a; color: #fff; font-size: 10px; padding: 1px 5px; border-radius: 3px; white-space: nowrap; }}
  .bbox:hover .bbox-label, .bbox.active .bbox-label {{ display: block; }}
  .metrics {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 16px; }}
  .metric {{ background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }}
  .metric .label {{ font-size: 11px; color: var(--muted); }}
  .metric .val {{ font-size: 18px; font-weight: 700; margin-top: 2px; }}
  h2 {{ font-size: 13px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin: 16px 0 8px; }}
  .exc-card {{ background: var(--panel); border: 1px solid var(--border); border-left-width: 4px; border-radius: 6px; padding: 10px 12px; margin-bottom: 8px; cursor: pointer; }}
  .exc-error {{ border-left-color: var(--red); }}
  .exc-warning {{ border-left-color: var(--amber); }}
  .exc-top {{ display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }}
  .badge {{ font-size: 11px; font-weight: 700; padding: 2px 6px; border-radius: 4px; }}
  .badge-error {{ background: rgba(239,68,68,0.2); color: var(--red); }}
  .badge-warning {{ background: rgba(245,158,11,0.2); color: var(--amber); }}
  .exc-path {{ font-family: monospace; font-size: 12px; color: var(--blue); }}
  .exc-msg {{ font-size: 13px; color: var(--text); }}
  .empty-ok {{ padding: 12px; background: rgba(34,197,94,0.12); border: 1px solid var(--green); border-radius: 6px; color: var(--green); font-size: 13px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; background: var(--panel); border-radius: 8px; overflow: hidden; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); }}
  th {{ color: var(--muted); font-weight: 600; background: #162032; }}
  tr.field-row {{ cursor: pointer; }}
  tr.field-row:hover, tr.field-row.active {{ background: rgba(56,189,248,0.12); }}
  .dot {{ display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; }}
  .dot-green {{ background: var(--green); }} .dot-amber {{ background: var(--amber); }} .dot-red {{ background: var(--red); }}
  .status-pill {{ font-size: 11px; padding: 2px 6px; border-radius: 4px; }}
  .status-green {{ background: rgba(34,197,94,0.15); color: var(--green); }}
  .status-amber {{ background: rgba(245,158,11,0.15); color: var(--amber); }}
  .status-red {{ background: rgba(239,68,68,0.15); color: var(--red); }}
  details {{ margin-top: 16px; }}
  pre {{ background: #0b1120; border: 1px solid var(--border); border-radius: 6px; padding: 12px; font-size: 11px; overflow-x: auto; color: #cbd5e1; }}
</style>
</head>
<body>
<header>
  <h1>Verifiable PDF &rarr; JSON Review &middot; {html.escape(result.document_name)}</h1>
  <span class="summary-pill {badge_cls}">{html.escape(s.overall_status)} ({s.auto_pass_rate * 100:.0f}% auto-verified)</span>
</header>
<div class="layout">
  <div class="left-pane">
    {''.join(pages_html)}
  </div>
  <div class="right-pane">
    <div class="metrics">
      <div class="metric"><div class="label">Auto-Verified</div><div class="val" style="color:var(--green)">{s.auto_verified_fields}</div></div>
      <div class="metric"><div class="label">Needs Review</div><div class="val" style="color:var(--amber)">{s.review_required_fields}</div></div>
      <div class="metric"><div class="label">Unidentified</div><div class="val" style="color:var(--muted)">{s.unidentified_fields}</div></div>
      <div class="metric"><div class="label">Exceptions</div><div class="val" style="color:var(--red)">{len(result.exceptions)}</div></div>
    </div>

    <h2>Exceptions Queue ({len(result.exceptions)})</h2>
    {''.join(exceptions_html)}

    <h2>Grounded Fields (Click to Highlight)</h2>
    <table>
      <thead><tr><th>Field</th><th>Value</th><th>BBox (0-1000)</th><th>Conf</th><th>Status / Flags</th></tr></thead>
      <tbody>{''.join(rows_html)}</tbody>
    </table>

    <details>
      <summary style="cursor:pointer;color:var(--blue);font-size:13px;">View Full Output JSON</summary>
      <pre>{raw_json}</pre>
    </details>
  </div>
</div>
<script>
  function highlightField(path) {{
    document.querySelectorAll('.bbox.active, tr.field-row.active').forEach(el => el.classList.remove('active'));
    document.querySelectorAll(`[data-path="${{CSS.escape(path)}}"]`).forEach(el => {{
      el.classList.add('active');
      if (el.classList.contains('bbox')) {{
        el.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
      }}
    }});
  }}
</script>
</body>
</html>
"""
