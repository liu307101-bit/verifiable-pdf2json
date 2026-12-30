from __future__ import annotations

import csv
import html
from pathlib import Path

from .pipeline import extract_pdf
from .review_html import render_review_html


def run_batch(
    input_dir: Path,
    out_dir: Path,
    dpi: int = 200,
    force_ocr: bool = False,
) -> list[dict]:
    """
    Process all PDFs in input_dir, writing per-document JSON + review HTML,
    plus batch_summary.csv and batch_report.html.
    """
    pdfs = sorted(input_dir.glob("*.pdf"))
    out_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    for pdf in pdfs:
        result, parsed = extract_pdf(pdf, dpi=dpi, force_ocr=force_ocr)
        (out_dir / f"{pdf.stem}.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
        review_name = f"{pdf.stem}_review.html"
        (out_dir / review_name).write_text(render_review_html(result, parsed), encoding="utf-8")

        s = result.summary
        codes = sorted({e.code for e in result.exceptions})
        mode = "OCR" if any(p.is_scanned for p in result.pages) else "Native"
        rows.append(
            {
                "document": pdf.name,
                "pages": result.num_pages,
                "mode": mode,
                "overall_status": s.overall_status,
                "auto_verified_fields": s.auto_verified_fields,
                "total_fields": s.total_fields,
                "auto_pass_rate": f"{s.auto_pass_rate * 100:.1f}%",
                "exceptions_count": len(result.exceptions),
                "exception_codes": ", ".join(codes) if codes else "None",
                "total_amount": result.invoice.total.value,
                "review_html": review_name,
            }
        )

    csv_path = out_dir / "batch_summary.csv"
    fieldnames = [
        "document",
        "pages",
        "mode",
        "overall_status",
        "auto_verified_fields",
        "total_fields",
        "auto_pass_rate",
        "exceptions_count",
        "exception_codes",
        "total_amount",
        "review_html",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    total_docs = len(rows)
    auto_docs = sum(1 for r in rows if r["overall_status"] == "AUTO_VERIFIED")
    review_docs = total_docs - auto_docs
    total_exc = sum(r["exceptions_count"] for r in rows)

    tr_html = []
    for r in rows:
        cls = "ok" if r["overall_status"] == "AUTO_VERIFIED" else "warn"
        tr_html.append(
            f"<tr>"
            f"<td><strong>{html.escape(r['document'])}</strong></td>"
            f"<td>{r['pages']}</td>"
            f"<td>{html.escape(r['mode'])}</td>"
            f"<td><span class='pill {cls}'>{html.escape(r['overall_status'])}</span></td>"
            f"<td>{r['auto_verified_fields']}/{r['total_fields']} ({r['auto_pass_rate']})</td>"
            f"<td>{r['exceptions_count']}</td>"
            f"<td><code>{html.escape(r['exception_codes'])}</code></td>"
            f"<td><a href='{html.escape(r['review_html'])}'>Open Review &rarr;</a></td>"
            f"</tr>"
        )

    report_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Batch Verification Report</title>
<style>
  body {{ margin: 0; font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #f1f5f9; padding: 28px; }}
  h1 {{ margin: 0 0 18px; font-size: 20px; }}
  .cards {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 22px; }}
  .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 14px; }}
  .card .k {{ font-size: 12px; color: #94a3b8; }}
  .card .v {{ font-size: 24px; font-weight: 700; margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; background: #1e293b; border-radius: 8px; overflow: hidden; font-size: 13px; }}
  th, td {{ padding: 10px 12px; border-bottom: 1px solid #334155; text-align: left; }}
  th {{ background: #162032; color: #94a3b8; font-weight: 600; }}
  .pill {{ padding: 3px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; }}
  .pill.ok {{ background: rgba(34,197,94,0.18); color: #22c55e; }}
  .pill.warn {{ background: rgba(245,158,11,0.18); color: #f59e0b; }}
  a {{ color: #38bdf8; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
</style>
</head>
<body>
  <h1>Batch Verifiable Extraction Audit ({total_docs} documents)</h1>
  <div class="cards">
    <div class="card"><div class="k">Total Documents</div><div class="v">{total_docs}</div></div>
    <div class="card"><div class="k">Auto-Verified Docs</div><div class="v" style="color:#22c55e">{auto_docs}</div></div>
    <div class="card"><div class="k">Needs Review Docs</div><div class="v" style="color:#f59e0b">{review_docs}</div></div>
    <div class="card"><div class="k">Total Exceptions</div><div class="v" style="color:#ef4444">{total_exc}</div></div>
  </div>
  <table>
    <thead><tr><th>Document</th><th>Pages</th><th>Mode</th><th>Status</th><th>Fields Verified</th><th>Exceptions</th><th>Flags</th><th>Inspect</th></tr></thead>
    <tbody>{''.join(tr_html)}</tbody>
  </table>
</body>
</html>
"""
    (out_dir / "batch_report.html").write_text(report_html, encoding="utf-8")
    print(f"Batch complete: {total_docs} docs | Auto-verified: {auto_docs} | Needs review: {review_docs}")
    print(f"Audit CSV: {csv_path}")
    print(f"Audit Dashboard: {out_dir / 'batch_report.html'}")
    return rows
