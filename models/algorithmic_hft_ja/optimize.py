"""Optimize the bilingual PDF without rasterizing its charts or typeset pages."""

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pikepdf as pdf
from outlines import share_outlines, shorten_outline_names
from resources import canonical_resources
from streams import optimize_flate, optimize_jpegs


def save(document, path, *, outlines=False):
    options = dict(
        compress_streams=True,
        object_stream_mode=pdf.ObjectStreamMode.generate,
        deterministic_id=True,
        recompress_flate=False,
    )
    if not outlines:
        options["stream_decode_level"] = pdf.StreamDecodeLevel.none
    document.save(path, **options)


def optimize(source, output, jpegtran, qpdf, jobs):
    if source.resolve() == output.resolve() or output.exists():
        raise FileExistsError(f"Choose a new output file: {output}")
    if not source.is_file():
        raise FileNotFoundError(source)
    with tempfile.TemporaryDirectory(prefix=".hft-pdf-", dir=output.parent) as work:
        work = Path(work)
        shared, local, compressed, final = (
            work / name for name in ("forms.pdf", "local.pdf", "streams.pdf", "final.pdf")
        )
        with pdf.open(source) as document:
            pages = len(document.pages)
            if document.is_encrypted:
                raise ValueError("This workflow expects an unencrypted source PDF.")
            forms, outlines = share_outlines(document)
            pdf.settings.set_flate_compression_level(9)
            save(document, shared, outlines=True)
        print(f"Shared {outlines:,} distinct paths across {forms:,} source-page forms.", flush=True)

        pdf.settings.set_flate_compression_level(6)
        with pdf.open(shared) as document:
            renamed = shorten_outline_names(document)
            save(document, local)
        shared.unlink()
        print(
            f"Shortened outline references in {renamed:,} page-local resource dictionaries.",
            flush=True,
        )

        with pdf.open(local) as document:
            images = optimize_jpegs(document, jpegtran, jobs)
            streams = optimize_flate(document, jobs)
            save(document, compressed)
        local.unlink()
        print(f"Optimized {images:,} JPEG streams and {streams:,} Flate streams.", flush=True)

        with pdf.open(compressed) as document:
            merged = canonical_resources(document)
            save(document, final)
        compressed.unlink()
        subprocess.run([qpdf, "--check", str(final)], check=True)
        with pdf.open(final) as document:
            if len(document.pages) != pages:
                raise ValueError("Page count changed.")
        # The temporary file and destination share a filesystem; this creates the
        # finished name atomically and never overwrites another process's output.
        os.link(final, output)
        print(
            f"Consolidated {merged:,} resources. {source.stat().st_size:,} -> {output.stat().st_size:,} bytes.",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Original bilingual PDF")
    parser.add_argument("output", type=Path, help="New local output PDF")
    parser.add_argument("--jpegtran", default="jpegtran", help="Executable from libjpeg-turbo")
    parser.add_argument(
        "--jobs", type=int, default=6, help="JPEG and Flate worker count (default: 6)"
    )
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    tool = shutil.which(args.jpegtran)
    qpdf = shutil.which("qpdf")
    if not tool or not qpdf:
        parser.error("Both jpegtran (or --jpegtran PATH) and qpdf must be available")
    optimize(args.source, args.output, tool, qpdf, args.jobs)


if __name__ == "__main__":
    main()
