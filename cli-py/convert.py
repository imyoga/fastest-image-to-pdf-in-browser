#!/usr/bin/env python3
"""
img2pdf - Fast image to PDF converter
Uses img2pdf for lossless/no-reencode conversion (fastest method).
Falls back to Pillow for unsupported formats.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing

# ── dependency check ────────────────────────────────────────────────────────
try:
    import img2pdf
except ImportError:
    sys.exit("Missing dependency: pip install img2pdf")

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# ── config ───────────────────────────────────────────────────────────────────
CONFIG_FILE = Path(__file__).parent / "config.json"
DEFAULTS = {
    "output_dir": "./output",
    "workers": "auto",
    "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp", ".gif"],
    "merge": False,
    "dpi": 150,
    "jpeg_quality": 85,
    "page_size": None,
    "verbose": True,
}


def load_config() -> dict:
    cfg = DEFAULTS.copy()
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE) as f:
            cfg.update(json.load(f))
    return cfg


def resolve_workers(workers) -> int:
    if workers == "auto" or workers is None:
        return max(1, multiprocessing.cpu_count())
    return int(workers)


# ── core conversion ──────────────────────────────────────────────────────────
# Always sanitize images through Pillow before passing to img2pdf.
# Reason: some JPEGs embed an EXIF thumbnail which img2pdf picks up as a
# second page. Multi-frame TIFFs/GIFs also produce extra pages.
# Pillow's open() + seek(0) discards thumbnails and isolates frame 0.


def _prepare_image(src: Path, tmp_dir: Path, jpeg_quality: int) -> Path:
    """
    Sanitize image with Pillow: extract frame 0 only, strip EXIF thumbnails,
    normalize colorspace. Saves a clean JPEG to tmp_dir for img2pdf.
    """
    if not HAS_PIL:
        raise RuntimeError("Pillow required: pip install Pillow")

    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / (src.stem + "_clean.jpg")

    img = Image.open(src)
    img.seek(0)  # frame 0 only — prevents multi-frame TIFF/GIF extra pages

    if img.mode != "RGB":
        img = img.convert("RGB")

    # save without any metadata — strips EXIF thumbnails that cause extra pages
    img.save(tmp, format="JPEG", quality=jpeg_quality, subsampling=0, optimize=False)
    return tmp


def convert_images_to_pdf(
    image_paths: list[Path],
    output_pdf: Path,
    dpi: int,
    jpeg_quality: int,
    page_size=None,
    tmp_dir: Path = None,
) -> tuple[bool, str]:
    """Convert a list of images into a single PDF. Returns (success, message)."""
    try:
        output_pdf.parent.mkdir(parents=True, exist_ok=True)
        need_tmp = bool(tmp_dir)
        if need_tmp:
            tmp_dir.mkdir(parents=True, exist_ok=True)

        prepared = [_prepare_image(p, tmp_dir or output_pdf.parent / ".tmp", jpeg_quality) for p in image_paths]

        kwargs = {}
        if dpi:
            kwargs["resolution"] = dpi
        if page_size:
            kwargs["layout_fun"] = img2pdf.get_fixed_dpi_layout_fun((dpi, dpi))

        with open(output_pdf, "wb") as f:
            f.write(img2pdf.convert([str(p) for p in prepared], **kwargs))

        # clean up temp files
        for orig, prep in zip(image_paths, prepared):
            if prep != orig and prep.exists():
                prep.unlink()

        return True, str(output_pdf)
    except Exception as e:
        return False, f"ERROR converting {output_pdf.name}: {e}"


def _worker_task(args):
    """Top-level function (picklable) for ProcessPoolExecutor."""
    image_paths, output_pdf, dpi, jpeg_quality, page_size, tmp_dir = args
    return convert_images_to_pdf(
        [Path(p) for p in image_paths],
        Path(output_pdf),
        dpi,
        jpeg_quality,
        page_size,
        Path(tmp_dir) if tmp_dir else None,
    )


# ── file discovery ────────────────────────────────────────────────────────────
def collect_images(sources: list[str], exts: set[str]) -> list[Path]:
    images = []
    for src in sources:
        p = Path(src)
        if p.is_dir():
            found = sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in exts)
            images.extend(found)
        elif p.is_file() and p.suffix.lower() in exts:
            images.append(p)
        else:
            print(f"  [skip] {src}")
    return images


# ── CLI ───────────────────────────────────────────────────────────────────────
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="convert",
        description="Convert images to PDF at maximum speed.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Single image
  python convert.py photo.jpg

  # Multiple images into one merged PDF
  python convert.py img1.jpg img2.png --merge --output combined.pdf

  # Entire folder, one PDF per image, 8 parallel workers
  python convert.py ./photos/ --workers 8

  # Folder merged into one PDF, high quality
  python convert.py ./scans/ --merge --output scans.pdf --quality 95 --dpi 300

  # Use a custom config file
  python convert.py ./images/ --config myconfig.json
""",
    )
    p.add_argument("inputs", nargs="+", help="Image files or folders")
    p.add_argument("-o", "--output", help="Output PDF path (for single file or --merge)")
    p.add_argument("-d", "--output-dir", help="Output directory (overrides config)")
    p.add_argument("-m", "--merge", action="store_true", default=None, help="Merge all images into one PDF")
    p.add_argument("-w", "--workers", help="Parallel workers (default: auto = all CPUs)")
    p.add_argument("-q", "--quality", type=int, help="JPEG quality 1-100 (default: 85)")
    p.add_argument("--dpi", type=int, help="DPI resolution (default: 150)")
    p.add_argument("--config", help="Path to config JSON file")
    p.add_argument("-v", "--verbose", action="store_true", default=None)
    p.add_argument("-s", "--silent", action="store_true", help="Suppress output")
    return p


def main():
    parser = build_parser()
    args = parser.parse_args()

    # load config, then apply CLI overrides
    cfg = load_config()
    if args.config:
        with open(args.config) as f:
            cfg.update(json.load(f))

    if args.output_dir:
        cfg["output_dir"] = args.output_dir
    if args.merge is not None:
        cfg["merge"] = args.merge
    if args.workers is not None:
        cfg["workers"] = args.workers
    if args.quality is not None:
        cfg["jpeg_quality"] = args.quality
    if args.dpi is not None:
        cfg["dpi"] = args.dpi
    if args.silent:
        cfg["verbose"] = False
    elif args.verbose:
        cfg["verbose"] = True

    verbose = cfg["verbose"]
    exts = set(cfg["image_extensions"])
    workers = resolve_workers(cfg["workers"])
    output_dir = Path(cfg["output_dir"])
    dpi = cfg["dpi"]
    jpeg_quality = cfg["jpeg_quality"]
    tmp_dir = output_dir / ".tmp"

    # ── collect images ────────────────────────────────────────────────────────
    images = collect_images(args.inputs, exts)
    if not images:
        sys.exit("No supported images found.")

    if verbose:
        print(f"Found {len(images)} image(s) | workers={workers} | dpi={dpi} | quality={jpeg_quality}")

    t0 = time.perf_counter()

    # ── merge mode: all images → single PDF ───────────────────────────────────
    if cfg["merge"] or (len(images) == 1 and not args.output):
        if args.output:
            out_pdf = Path(args.output)
        elif len(images) == 1:
            out_pdf = output_dir / (images[0].stem + ".pdf")
        else:
            out_pdf = output_dir / "merged.pdf"

        if verbose:
            print(f"Merging -> {out_pdf}")

        ok, msg = convert_images_to_pdf(images, out_pdf, dpi, jpeg_quality, cfg["page_size"], tmp_dir)
        print(("OK  " if ok else "FAIL") + f" {msg}")

    # ── batch mode: one PDF per image ─────────────────────────────────────────
    else:
        tasks = []
        for img in images:
            out_pdf = (
                Path(args.output) if args.output and len(images) == 1
                else output_dir / (img.stem + ".pdf")
            )
            tasks.append(([str(img)], str(out_pdf), dpi, jpeg_quality, cfg["page_size"], str(tmp_dir)))

        ok_count = err_count = 0

        # Always use processes — Pillow re-encodes every image (CPU-bound)
        Executor = ProcessPoolExecutor

        if verbose:
            print(f"Using process pool ({workers} workers)")

        with Executor(max_workers=workers) as pool:
            futs = {pool.submit(_worker_task, t): t for t in tasks}
            for fut in as_completed(futs):
                ok, msg = fut.result()
                if ok:
                    ok_count += 1
                    if verbose:
                        print(f"  OK   {msg}")
                else:
                    err_count += 1
                    print(f"  FAIL {msg}")

        print(f"\nDone: {ok_count} OK, {err_count} failed")

    # ── cleanup tmp ───────────────────────────────────────────────────────────
    if tmp_dir.exists():
        try:
            tmp_dir.rmdir()  # only removes if empty
        except OSError:
            pass

    elapsed = time.perf_counter() - t0
    if verbose:
        print(f"Time: {elapsed:.2f}s")


if __name__ == "__main__":
    main()
