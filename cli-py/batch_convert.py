#!/usr/bin/env python3
"""
batch_convert.py — Run multiple PDF conversions with different presets.
Each preset produces one merged PDF named after its settings.

Usage:
  python batch_convert.py <image_folder> [--output-dir ./output] [--workers auto]

Example:
  python batch_convert.py "C:/Users/yogesh.moradiya/Downloads/book"
  python batch_convert.py "C:/Users/yogesh.moradiya/Downloads/book" --output-dir ./pdfs --workers 16
"""

import argparse
import multiprocessing
import sys
import time
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed

# ── 15 presets ────────────────────────────────────────────────────────────────
# name          : used in output filename
# dpi           : resolution embedded in PDF (affects page size / print quality)
# quality       : JPEG compression quality (1-100)
# label         : human-readable description shown in summary

PRESETS = [
    {"name": "ultra-hd",          "dpi": 600, "quality": 98,  "label": "Ultra HD — max quality, largest file"},
    {"name": "archive",           "dpi": 400, "quality": 100, "label": "Archival — lossless quality, 400 DPI"},
    {"name": "print-pro",         "dpi": 300, "quality": 95,  "label": "Print Pro — 300 DPI, near-lossless"},
    {"name": "print-standard",    "dpi": 300, "quality": 85,  "label": "Print Standard — 300 DPI, standard quality"},
    {"name": "print-draft",       "dpi": 300, "quality": 70,  "label": "Print Draft — 300 DPI, reduced quality"},
    {"name": "balanced-hd",       "dpi": 200, "quality": 90,  "label": "Balanced HD — 200 DPI, high quality"},
    {"name": "balanced",          "dpi": 150, "quality": 85,  "label": "Balanced — 150 DPI, general purpose"},
    {"name": "ebook",             "dpi": 150, "quality": 90,  "label": "eBook — 150 DPI, optimized for screens"},
    {"name": "balanced-light",    "dpi": 150, "quality": 75,  "label": "Balanced Light — 150 DPI, smaller file"},
    {"name": "web-hd",            "dpi": 120, "quality": 80,  "label": "Web HD — 120 DPI, good for web viewing"},
    {"name": "web-standard",      "dpi": 96,  "quality": 75,  "label": "Web Standard — 96 DPI, web optimized"},
    {"name": "web-light",         "dpi": 96,  "quality": 60,  "label": "Web Light — 96 DPI, lightweight"},
    {"name": "mobile",            "dpi": 72,  "quality": 70,  "label": "Mobile — 72 DPI, small download size"},
    {"name": "draft",             "dpi": 72,  "quality": 50,  "label": "Draft — 72 DPI, minimal file size"},
    {"name": "thumbnail-preview", "dpi": 72,  "quality": 35,  "label": "Thumbnail Preview — tiny file for previews"},

    # ── small-file presets (pixel resize + compression) ───────────────────────
    # max_width: images are scaled down so the longest side fits within this px
    {"name": "small-print",   "dpi": 150, "quality": 80, "max_width": 1600, "label": "Small Print  — 1600px, 150 DPI, ~80-100 MB"},
    {"name": "small-screen",  "dpi": 96,  "quality": 75, "max_width": 1400, "label": "Small Screen — 1400px,  96 DPI, ~60-80 MB"},
    {"name": "small-balanced","dpi": 96,  "quality": 65, "max_width": 1200, "label": "Small Balanced — 1200px, 96 DPI, ~45-60 MB"},
    {"name": "small-web",     "dpi": 72,  "quality": 60, "max_width": 1024, "label": "Small Web    — 1024px,  72 DPI, ~30-45 MB"},
    {"name": "small-mobile",  "dpi": 72,  "quality": 50, "max_width": 800,  "label": "Small Mobile —  800px,  72 DPI, ~20-30 MB"},
    {"name": "micro",         "dpi": 72,  "quality": 40, "max_width": 600,  "label": "Micro        —  600px,  72 DPI, ~10-20 MB"},
]


# ── helpers ───────────────────────────────────────────────────────────────────
def resolve_workers(w) -> int:
    if w == "auto" or w is None:
        return max(1, multiprocessing.cpu_count())
    return int(w)


def collect_images(folder: Path) -> list[Path]:
    exts = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp", ".gif"}
    return sorted(f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in exts)


def human_size(path: Path) -> str:
    b = path.stat().st_size
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} TB"


# ── per-preset worker (runs in subprocess) ────────────────────────────────────
def _run_preset(args):
    preset, image_paths_str, output_pdf_str = args

    # import here so each subprocess gets a clean import
    from pathlib import Path
    from PIL import Image
    import img2pdf

    image_paths = [Path(p) for p in image_paths_str]
    output_pdf  = Path(output_pdf_str)
    dpi         = preset["dpi"]
    quality     = preset["quality"]
    max_width   = preset.get("max_width")  # None means no resize

    try:
        output_pdf.parent.mkdir(parents=True, exist_ok=True)
        tmp_dir = output_pdf.parent / ".tmp" / preset["name"]
        tmp_dir.mkdir(parents=True, exist_ok=True)

        clean_paths = []
        for src in image_paths:
            tmp = tmp_dir / (src.stem + "_clean.jpg")
            img = Image.open(src)
            img.seek(0)
            if img.mode != "RGB":
                img = img.convert("RGB")
            if max_width and max(img.size) > max_width:
                # scale so longest side == max_width, preserve aspect ratio
                img.thumbnail((max_width, max_width), Image.LANCZOS)
            img.save(tmp, format="JPEG", quality=quality, subsampling=0, optimize=False)
            clean_paths.append(tmp)

        with open(output_pdf, "wb") as f:
            f.write(img2pdf.convert([str(p) for p in clean_paths], resolution=dpi))

        # cleanup tmp
        for p in clean_paths:
            if p.exists():
                p.unlink()
        try:
            tmp_dir.rmdir()
        except OSError:
            pass

        return True, preset["name"], str(output_pdf)
    except Exception as e:
        return False, preset["name"], str(e)


# ── main ──────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="Batch convert a folder of images to PDF using 15 quality presets.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("folder", help="Folder containing images")
    parser.add_argument("-o", "--output-dir", default="./output", help="Output directory (default: ./output)")
    parser.add_argument("-w", "--workers", default="auto", help="Parallel preset workers (default: auto)")
    parser.add_argument("--presets", nargs="*", help="Run only specific presets by name (default: all)")
    args = parser.parse_args()

    folder     = Path(args.folder)
    output_dir = Path(args.output_dir)
    workers    = resolve_workers(args.workers)
    stem       = folder.name  # use folder name as PDF base name

    if not folder.is_dir():
        sys.exit(f"Not a folder: {folder}")

    images = collect_images(folder)
    if not images:
        sys.exit(f"No supported images found in {folder}")

    presets = PRESETS
    if args.presets:
        names   = set(args.presets)
        presets = [p for p in PRESETS if p["name"] in names]
        if not presets:
            sys.exit(f"No matching presets found. Available: {[p['name'] for p in PRESETS]}")

    print(f"Images  : {len(images)}")
    print(f"Presets : {len(presets)}")
    print(f"Workers : {workers}")
    print(f"Output  : {output_dir.resolve()}")
    print()

    # Build tasks — each preset gets its own output filename encoding the settings
    tasks = []
    for preset in presets:
        # Filename: book_dpi300_q95_print-pro.pdf  or  book_dpi96_q65_1200px_small-balanced.pdf
        size_tag = f"_{preset['max_width']}px" if preset.get("max_width") else ""
        pdf_name = f"{stem}_dpi{preset['dpi']}_q{preset['quality']}{size_tag}_{preset['name']}.pdf"
        output_pdf = output_dir / pdf_name
        tasks.append((preset, [str(p) for p in images], str(output_pdf)))

    # Print preset table
    print(f"{'Preset':<22} {'DPI':>5} {'Quality':>8} {'MaxPx':>7}  Description")
    print("-" * 80)
    for p in presets:
        px = str(p["max_width"]) if p.get("max_width") else "full"
        print(f"  {p['name']:<20} {p['dpi']:>5} {p['quality']:>8}% {px:>7}  {p['label']}")
    print()

    t0 = time.perf_counter()
    results = []

    # Run presets in parallel — each preset uses its own subprocess
    with ProcessPoolExecutor(max_workers=min(workers, len(tasks))) as pool:
        futs = {pool.submit(_run_preset, t): t[0]["name"] for t in tasks}
        done = 0
        for fut in as_completed(futs):
            ok, name, info = fut.result()
            done += 1
            if ok:
                size = human_size(Path(info))
                print(f"  [{done:>2}/{len(tasks)}] OK   {name:<22} {size:>9}  ->  {Path(info).name}")
            else:
                print(f"  [{done:>2}/{len(tasks)}] FAIL {name:<22}  ERROR: {info}")
            results.append((ok, name, info))

    elapsed = time.perf_counter() - t0
    ok_count   = sum(1 for r in results if r[0])
    fail_count = len(results) - ok_count

    # cleanup root tmp dir
    tmp_root = output_dir / ".tmp"
    if tmp_root.exists():
        try:
            tmp_root.rmdir()
        except OSError:
            pass

    print()
    print(f"Done: {ok_count} OK, {fail_count} failed in {elapsed:.1f}s")

    if ok_count:
        # Summary table sorted by file size
        print()
        print(f"{'Output PDF':<55} {'Size':>9}")
        print("-" * 66)
        pdfs = [(Path(info), name) for ok, name, info in results if ok]
        pdfs.sort(key=lambda x: x[0].stat().st_size)
        for path, name in pdfs:
            print(f"  {path.name:<53} {human_size(path):>9}")


if __name__ == "__main__":
    main()
