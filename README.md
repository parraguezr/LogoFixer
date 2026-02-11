# LogoFixer

Batch processor for logo files that creates normalized transparent silhouettes on a fixed canvas.

For each input image, it generates:
- `<name>__a4_black.png`
- `<name>__a4_white.png`
- `<name>__a4_gray.png`

## Features

- Recursive image scan (`.png`, `.jpg`, `.jpeg`, `.webp`, `.tif`, `.tiff`, `.bmp`)
- Multiple background removal modes:
  - `threshold` (best for most clean logo-on-solid-background inputs)
  - `rembg` (fallback for complex backgrounds)
  - `auto` (default; includes source-alpha detection and method selection)
- Fixed output canvas with centering and margin control
- DPI metadata support for print workflows

## Requirements

- Python 3.9+

Install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

## Usage

Basic run:

```bash
python batch_logos.py --input /path/to/logos --recursive --method auto
```

Outputs are written to:

```text
/path/to/logos/output/
```

### Useful options

- `--canvas 600x400`
- `--margin 0.10`
- `--dpi 300`
- `--method auto|threshold|rembg`

Threshold tuning:

- `--tolerance`
- `--border-frac`
- `--blur-ksize`
- `--morph-ksize`
- `--morph-iters`

## Notes

- White logos may look blank in some image viewers because they are white on transparent background.
- If a source image already has meaningful alpha, `auto` can preserve that (`source-alpha`) to avoid unnecessary degradation.
