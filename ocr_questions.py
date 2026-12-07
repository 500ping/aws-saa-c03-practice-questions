"""OCR the SAA-C03 question PDF with Amazon Textract and write the text to a .txt file.

Each page is rendered to PNG with pypdfium2 and sent to Textract's synchronous
DetectDocumentText API (5 pages in parallel by default). The returned lines are
re-assembled into rows and paragraphs in reading order. Per-page results are
cached as JSON, so re-running only re-does the text assembly unless --force.

AWS credentials are read from .env next to this script:
    AWS_ACCESS_KEY_ID=...
    AWS_SECRET_ACCESS_KEY=...
    AWS_SESSION_TOKEN=...      # only for temporary credentials
    AWS_REGION=us-east-1

Usage:
    uv run ocr_questions.py                      # all pages
    uv run ocr_questions.py --pages 1-5          # 1-based, inclusive
    uv run ocr_questions.py --force              # ignore the cache
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import boto3
import pypdfium2 as pdfium
from botocore.config import Config
from dotenv import load_dotenv

ROOT = Path(__file__).parent
DEFAULT_PDF = ROOT / "AWS Certified Solutions Architect Associate SAA-C03.pdf"
DEFAULT_OUT = ROOT / "questions.txt"
DEFAULT_CACHE = ROOT / "textract_cache"

# Watermark stamped across the pages; not part of any question.
WATERMARK = re.compile(r"\b[Il1]amrushabhshahh?\b", re.IGNORECASE)


def parse_pages(spec: str | None, total: int) -> list[int]:
    """Turn '1-3,7' into zero-based page indices."""
    if not spec:
        return list(range(total))
    pages: set[int] = set()
    for part in spec.split(","):
        a, _, b = part.partition("-")
        start, end = int(a), int(b or a)
        pages.update(range(start - 1, min(end, total)))
    return sorted(p for p in pages if 0 <= p < total)


def make_client(workers: int):
    load_dotenv(ROOT / ".env", override=True)
    if not (os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY")):
        sys.exit("Missing AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY in .env")
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
    config = Config(retries={"mode": "adaptive", "max_attempts": 10}, max_pool_connections=workers)
    return boto3.client("textract", region_name=region, config=config)


def render_png(pdf: pdfium.PdfDocument, index: int, scale: float) -> tuple[bytes, int, int]:
    image = pdf[index].render(scale=scale).to_pil().convert("L")
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), image.width, image.height


def textract_page(client, index: int, png: bytes, width: int, height: int) -> dict:
    resp = client.detect_document_text(Document={"Bytes": png})
    texts, scores, boxes = [], [], []
    for block in resp["Blocks"]:
        if block["BlockType"] != "LINE":
            continue
        bb = block["Geometry"]["BoundingBox"]
        x1, y1 = bb["Left"] * width, bb["Top"] * height
        texts.append(block["Text"])
        scores.append(block["Confidence"] / 100)
        boxes.append([round(x1), round(y1), round(x1 + bb["Width"] * width), round(y1 + bb["Height"] * height)])
    return {"page": index + 1, "texts": texts, "scores": scores, "boxes": boxes}


def assemble_text(page: dict) -> str:
    """Group line boxes into rows, then rows into paragraphs."""
    items = []
    for box, text in zip(page["boxes"], page["texts"]):
        text = re.sub(r"\s{2,}", " ", WATERMARK.sub("", text)).strip()
        if text:
            items.append((box, text))
    if not items:
        return ""

    line_h = statistics.median(b[3] - b[1] for b, _ in items)

    # Rows: boxes whose vertical centres are within half a line height.
    items.sort(key=lambda it: ((it[0][1] + it[0][3]) / 2, it[0][0]))
    rows: list[list] = []
    for box, text in items:
        cy = (box[1] + box[3]) / 2
        if rows and abs(cy - rows[-1][0]) < line_h * 0.5:
            rows[-1][1].append((box, text))
        else:
            rows.append([cy, [(box, text)]])

    lines: list[tuple[float, float, str]] = []  # (top, bottom, text)
    for _, row in rows:
        row.sort(key=lambda it: it[0][0])
        parts = [row[0][1]]
        for (prev, _), (box, text) in zip(row, row[1:]):
            # A wide horizontal gap means separate columns (e.g. "Question #1 ... Topic 1").
            parts.append("    " if box[0] - prev[2] > line_h * 3 else " ")
            parts.append(text)
        top = min(b[1] for b, _ in row)
        bottom = max(b[3] for b, _ in row)
        lines.append((top, bottom, "".join(parts).strip()))

    out: list[str] = []
    prev_bottom = None
    for top, bottom, text in lines:
        if prev_bottom is not None and top - prev_bottom > line_h * 1.6:
            out.append("")
        out.append(text)
        prev_bottom = bottom
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdf", type=Path, default=DEFAULT_PDF)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--pages", help="1-based page ranges, e.g. 1-5,9")
    ap.add_argument("--scale", type=float, default=2.0, help="render scale (2.0 = 144 DPI)")
    ap.add_argument("--workers", type=int, default=5, help="parallel Textract requests")
    ap.add_argument("--force", action="store_true", help="re-run OCR even if cached")
    args = ap.parse_args()

    pdf = pdfium.PdfDocument(str(args.pdf))
    pages = parse_pages(args.pages, len(pdf))
    args.cache.mkdir(parents=True, exist_ok=True)
    cache_file = lambda i: args.cache / f"page_{i + 1:04d}.json"  # noqa: E731

    todo = [i for i in pages if args.force or not cache_file(i).exists()]
    start = time.time()
    if todo:
        client = make_client(args.workers)
        failed = []
        with ThreadPoolExecutor(args.workers) as pool:
            # pdfium is not thread-safe, so render here and only call Textract in the pool.
            futures = {pool.submit(textract_page, client, i, *render_png(pdf, i, args.scale)): i for i in todo}
            for n, fut in enumerate(as_completed(futures), 1):
                i = futures[fut]
                try:
                    page = fut.result()
                except Exception as exc:  # keep going; failed pages are retried next run
                    failed.append(i + 1)
                    print(f"[{n}/{len(todo)}] page {i + 1}: FAILED {exc}", flush=True)
                    continue
                cache_file(i).write_text(json.dumps(page, ensure_ascii=False))
                print(f"[{n}/{len(todo)}] page {i + 1}: {len(page['texts'])} lines", flush=True)
        if failed:
            sys.exit(f"{len(failed)} page(s) failed: {failed}. Re-run to retry; {args.out.name} not written.")

    texts = [
        f"===== Page {i + 1} =====\n{assemble_text(json.loads(cache_file(i).read_text()))}" for i in pages
    ]
    args.out.write_text("\n\n".join(texts) + "\n", encoding="utf-8")
    print(f"Wrote {args.out} ({len(pages)} pages, {time.time() - start:.0f}s)")


if __name__ == "__main__":
    main()
