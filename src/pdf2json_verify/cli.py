from __future__ import annotations

import argparse
from pathlib import Path

from .pipeline import extract_pdf
from .review_html import render_review_html


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="pdf2json-verify",
        description="Verifiable PDF-to-JSON extraction with layout grounding and dual-path checks.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ext = sub.add_parser("extract", help="Extract a PDF invoice into verifiable JSON + review HTML.")
    ext.add_argument("pdf", type=Path, help="Path to input PDF file")
    ext.add_argument("--out", type=Path, default=Path("out"), help="Output directory")
    ext.add_argument("--dpi", type=int, default=200, help="Render DPI (default: 200)")
    ext.add_argument("--force-ocr", action="store_true", help="Force OCR even on native text PDFs")
    ext.add_argument("--no-html", action="store_true", help="Skip generating review.html")

    bench = sub.add_parser("benchmark", help="Generate synthetic samples and run benchmark suite.")
    bench.add_argument("--out", type=Path, default=Path("out/benchmark"), help="Output directory")

    batch = sub.add_parser("batch", help="Process a directory of PDFs and export CSV + HTML audit report.")
    batch.add_argument("input_dir", type=Path, help="Directory containing PDF files")
    batch.add_argument("--out", type=Path, default=Path("out/batch"), help="Output directory")
    batch.add_argument("--dpi", type=int, default=200, help="Render DPI (default: 200)")
    batch.add_argument("--force-ocr", action="store_true", help="Force OCR even on native text PDFs")

    args = parser.parse_args()

    if args.command == "extract":
        args.out.mkdir(parents=True, exist_ok=True)
        result, parsed = extract_pdf(args.pdf, dpi=args.dpi, force_ocr=args.force_ocr)
        json_path = args.out / f"{args.pdf.stem}.json"
        json_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        print(f"Saved JSON: {json_path}")
        print(
            f"Status: {result.summary.overall_status} | "
            f"Auto-verified: {result.summary.auto_verified_fields}/{result.summary.total_fields} | "
            f"Exceptions: {len(result.exceptions)}"
        )
        if not args.no_html:
            html_path = args.out / f"{args.pdf.stem}_review.html"
            html_path.write_text(render_review_html(result, parsed), encoding="utf-8")
            print(f"Saved Review UI: {html_path}")

    elif args.command == "benchmark":
        from .benchmark import run_benchmark

        run_benchmark(args.out)

    elif args.command == "batch":
        from .batch import run_batch

        run_batch(args.input_dir, args.out, dpi=args.dpi, force_ocr=args.force_ocr)


if __name__ == "__main__":
    main()
