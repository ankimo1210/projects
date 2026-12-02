"""Compare two editions of the bilingual PDF, including the images extractable per page."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pymupdf

# Pages from both halves of the Cartea PDF, including equations, a figure and a glossary.
POPPLER_SAMPLE = (1, 42, 53, 122, 166, 232, 252, 303, 325, 362, 378, 447, 576, 627, 646)


def link_value(value):
    """PDF object numbers may change. Keep link actions, destinations, coordinates and styling."""
    if isinstance(value, dict):
        return {key: link_value(val) for key, val in value.items() if key != "xref"}
    if isinstance(value, (list, tuple, pymupdf.Point, pymupdf.Rect, pymupdf.Quad)):
        return [link_value(val) for val in value]
    return value


def pixmap_id(pixmap):
    return (
        pixmap.width,
        pixmap.height,
        pixmap.n,
        pixmap.alpha,
        hashlib.sha256(pixmap.samples_mv).digest(),
    )


def image_ids(page, cache):
    """Count identical extractable images only once per page, including their soft masks."""
    images = set()
    for xref, soft_mask, *_ in page.get_images(full=True):
        pair = []
        for number in (xref, soft_mask):
            if number and number not in cache:
                pixmap = pymupdf.Pixmap(page.parent, number)
                # Equivalent sRGB spaces may have different PDF names. Compare both the
                # native component samples and the decoded result in the same RGB space.
                rgb = pymupdf.Pixmap(pymupdf.csRGB, pixmap) if pixmap.colorspace else None
                cache[number] = pixmap_id(pixmap), pixmap_id(rgb) if rgb is not None else None
            pair.append(cache[number] if number else None)
        images.add(tuple(pair))
    return images


def page_values(page, cache):
    pixmap = page.get_pixmap(dpi=144, colorspace=pymupdf.csRGB, alpha=False, annots=True)
    pixels = pixmap_id(pixmap)
    del pixmap
    return {
        "pixels": pixels,
        "text": page.get_text(),
        "words": page.get_text("words"),
        "links": link_value(page.get_links()),
        "boxes": (page.rect, page.mediabox, page.cropbox, page.rotation),
        "images": image_ids(page, cache),
    }


def compare_pages(job):
    source, candidate, start, stop, stride = job
    mismatches = defaultdict(list)
    image_count = link_count = 0
    # Each process owns its documents. Reading into memory avoids thousands of seeks on
    # network-mounted inputs. Only hashes, never full page images, are retained between pages.
    with (
        pymupdf.open(stream=source.read_bytes(), filetype="pdf") as original,
        pymupdf.open(stream=candidate.read_bytes(), filetype="pdf") as optimized,
    ):
        src_cache, dst_cache = {}, {}
        for index in range(start, stop, stride):
            expected = page_values(original[index], src_cache)
            actual = page_values(optimized[index], dst_cache)
            image_count += len(expected["images"])
            link_count += len(expected["links"])
            for field, expected_value in expected.items():
                if actual[field] != expected_value:
                    mismatches[field].append(index + 1)
    return image_count, link_count, mismatches


def document_values(document):
    return {
        "page_count": len(document),
        "bookmarks": link_value(document.get_toc(simple=False)),
        "page_labels": document.get_page_labels(),
    }


def poppler_hash(binary, file, page):
    # Hash Poppler's raw RGB PPM (including width/height) without writing raster files.
    command = [binary, "-r", "216", "-f", str(page), "-l", str(page), "-singlefile", str(file)]
    with (
        tempfile.TemporaryFile() as errors,
        subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors) as process,
    ):
        checksum = hashlib.file_digest(process.stdout, "sha256").digest()
        if process.wait() != 0:
            errors.seek(0)
            raise RuntimeError(
                f"Poppler failed on page {page}: {errors.read().decode(errors='replace')}"
            )
    return checksum


def file_record(path):
    with path.open("rb") as stream:
        return {
            "bytes": path.stat().st_size,
            "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
        }


def verify(source, candidate, jobs, poppler):
    with pymupdf.open(source) as original, pymupdf.open(candidate) as optimized:
        if original.needs_pass or optimized.needs_pass:
            raise ValueError("Password-protected input is unsupported.")
        src, dst = document_values(original), document_values(optimized)
    pages = src["page_count"]
    report = {
        "source": file_record(source),
        "candidate": file_record(candidate),
        "source_pages": pages,
        "candidate_pages": dst["page_count"],
        "source_bookmarks": len(src["bookmarks"]),
        "document_differences": [key for key in src if src[key] != dst[key]],
        "render_dpi": 144,
    }
    shared = min(pages, dst["page_count"])
    # Stride through both halves so that workers share the cost of rendering scanned pages.
    workers = max(1, min(jobs, shared))
    tasks = [(source, candidate, first, shared, workers) for first in range(workers)]
    if workers == 1:
        parts = [compare_pages(tasks[0])]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            parts = list(pool.map(compare_pages, tasks))
    diff = defaultdict(list)
    for _, _, mismatch in parts:
        for field, indices in mismatch.items():
            diff[field].extend(indices)
    report["pages_compared"] = shared
    report["source_image_page_memberships_compared"] = sum(part[0] for part in parts)
    report["source_links_compared"] = sum(part[1] for part in parts)
    report["page_differences"] = {field: sorted(indices) for field, indices in diff.items()}
    if poppler and shared:
        sample = sorted({p for p in POPPLER_SAMPLE if p <= shared} | {shared})
        report["poppler"] = {
            "dpi": 216,
            "pages": sample,
            "different": [
                p
                for p in sample
                if poppler_hash(poppler, source, p) != poppler_hash(poppler, candidate, p)
            ],
        }
    else:
        report["poppler"] = {"pages": [], "different": []}
    report["match"] = not (report["document_differences"] or diff or report["poppler"]["different"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Original PDF")
    parser.add_argument("candidate", type=Path, help="PDF after optimization")
    parser.add_argument(
        "--jobs",
        type=int,
        default=min(os.cpu_count() or 1, 4),
        help="Page comparison workers (default: up to 4)",
    )
    parser.add_argument(
        "--poppler",
        choices=("auto", "required", "off"),
        default="auto",
        help="Second-engine 216 dpi sample with pdftoppm (default: auto)",
    )
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    if os.name == "nt" and args.jobs > 61:
        parser.error("Windows supports at most 61 page comparison workers")
    poppler = None if args.poppler == "off" else shutil.which("pdftoppm")
    if args.poppler == "required" and not poppler:
        parser.error("pdftoppm is required and was not found on PATH")
    try:
        report = verify(args.source.resolve(), args.candidate.resolve(), args.jobs, poppler)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["match"] else 1


if __name__ == "__main__":
    sys.exit(main())
