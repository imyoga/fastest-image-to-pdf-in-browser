# img2pdf

Fast CLI tool to convert images to PDF. Uses `img2pdf` for zero-re-encoding of JPEGs and parallel workers for batch jobs.

## Install

```bash
pip install img2pdf Pillow
```

## Usage

```bash
# Single image
python convert.py photo.jpg

# Multiple images -> merged PDF
python convert.py img1.jpg img2.png img3.jpg --merge --output combined.pdf

# Folder -> one PDF per image (uses all CPUs)
python convert.py ./photos/

# Folder -> single merged PDF
python convert.py ./scans/ --merge --output scans.pdf

# Custom quality/DPI/workers
python convert.py ./images/ --dpi 300 --quality 95 --workers 8

# Specify output directory
python convert.py ./images/ --output-dir ./converted/
```

## Options

| Flag | Default | Description |
|---|---|---|
| `-o, --output` | auto | Output PDF path |
| `-d, --output-dir` | `./output` | Output directory |
| `-m, --merge` | false | Merge all inputs into one PDF |
| `-w, --workers` | auto (all CPUs) | Parallel workers |
| `-q, --quality` | 95 | JPEG quality (1-100) |
| `--dpi` | 300 | Resolution |
| `--config` | `config.json` | Custom config file path |
| `-s, --silent` | false | Suppress output |

## Config

Edit `config.json` to change defaults:

```json
{
  "output_dir": "./output",
  "workers": "auto",
  "dpi": 300,
  "jpeg_quality": 95,
  "merge": false,
  "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp", ".gif"]
}
```

## Supported Formats

`.jpg` `.jpeg` `.png` `.tiff` `.tif` `.bmp` `.webp` `.gif`
