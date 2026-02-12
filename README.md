# LogoFixer

**Tired of manually cleaning up logos?** LogoFixer is a powerful command-line tool that automates the process of converting logos into clean, standardized formats. It takes a folder of images, removes their backgrounds, and generates consistent black, white, and gray silhouettes on a transparent, fixed-size canvas.

This tool is perfect for preparing logos for:
- **Digital asset management systems:** Ensure all logos are uniform and easy to use.
- **Print production:** Generate high-DPI assets ready for print workflows.
- **Web design:** Create consistent iconography for websites and apps.
- **Brand portals:** Standardize logo assets for partners and internal teams.

## What It Does

For each input image, LogoFixer generates three variants, perfectly centered and scaled on a transparent canvas.

| Input | Output (Black) | Output (White) | Output (Gray) |
| :---: | :---: | :---: | :---: |
| ![DTU Logo](docs/images/DTU.png) | ![DTU Black](docs/images/DTU__a4_black.png) | ![DTU White](docs/images/DTU__a4_white.png) | ![DTU Gray](docs/images/DTU__a4_gray.png) |
*Note: The white logo will appear blank in viewers that don't simulate a background.*

## Features

- **Batch Processing:** Recursively scans and processes entire folders of images.
- **Multiple Image Formats:** Supports `.png`, `.jpg`, `.jpeg`, `.webp`, `.tif`, `.tiff`, and `.bmp`.
- **Smart Background Removal:** Automatically detects the best method for background removal.
- **Standardized Output:** Creates three silhouette variants (black, white, gray) for each logo.
- **Canvas Control:** Places logos on a fixed-size canvas with customizable margins.
- **High-Resolution Support:** Sets DPI metadata for print-ready assets.

## Background Removal Methods

LogoFixer offers several methods for background removal, which can be specified with the `--method` flag.

- `auto` (Default): This is the recommended setting. It works in the following order:
    1.  **`source-alpha`**: If the input image already has a clean alpha channel (transparency), it will be used directly. This is the fastest and most reliable method if the source is good.
    2.  **`threshold`**: If the image has no alpha, this method is tried next. It's designed for logos on solid or near-solid backgrounds and is very effective for typical logo files.
    3.  **`rembg`**: If the `threshold` method fails to produce a clean result, the tool falls back to `rembg`, a more powerful AI-based background removal tool that can handle complex backgrounds.

- `threshold`: Forces the use of the thresholding method. This is fast and works well for logos on solid backgrounds. It has several tuning parameters (see Configuration below).

- `rembg`: Forces the use of the `rembg` library. Use this if you know your logos have complex backgrounds with gradients, photos, or noise.

## Requirements

- Python 3.9+

## Installation

1.  Clone this repository.
2.  It is highly recommended to use a Python virtual environment.

    ```bash
    python3 -m venv .venv
    source .venv/bin/activate
    ```

3.  Install the required dependencies:

    ```bash
    pip install --upgrade pip
    pip install -r requirements.txt
    ```

## Usage

Run the script from the command line, pointing it to your folder of logos.

```bash
python3 batch_logos.py --input /path/to/your/logos
```

The processed logos will be saved in a new `output` directory inside your input folder.

### Common Options

| Argument | Description | Default | Example |
| :--- | :--- | :--- | :--- |
| `--input` | Path to the folder containing logo images. | `~/Downloads/Logos` | `--input ./my_logos` |
| `--recursive` | Process subfolders within the input directory. | `False` | `--recursive` |
| `--canvas` | Dimensions of the output canvas in `WIDTHxHEIGHT`. | `600x400` | `--canvas 800x600` |
| `--margin` | Fraction of the canvas to leave as a margin (0.1 = 10%). | `0.10` | `--margin 0.05` |
| `--dpi` | DPI metadata to embed in the output PNGs. | `300` | `--dpi 600` |
| `--method` | Background removal method. | `auto` | `--method rembg` |

### `threshold` Method Tuning

If you are using the `threshold` method, you can fine-tune its behavior with these parameters:

| Argument | Description | Default |
| :--- | :--- | :--- |
| `--tolerance` | Color distance tolerance (LAB). Higher values treat more colors as background. | `25.0` |
| `--border-frac` | The fraction of the border used to sample the background color. | `0.08` |
| `--blur-ksize` | Size of the Gaussian blur kernel to reduce noise before thresholding. | `3` |
| `--morph-ksize`| Kernel size for morphological operations to close holes and remove noise. | `3` |
| `--morph-iters`| Number of iterations for morphological operations. | `1` |

## Notes

- **White Logos:** The `__a4_white.png` files are white silhouettes on a transparent background. They may appear as blank images in some viewers that do not render transparency correctly.
- **Dependencies:** The `rembg` library will download pre-trained models the first time it is used. An internet connection is required for this initial setup.