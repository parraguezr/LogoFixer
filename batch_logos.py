#!/usr/bin/env python3
"""
Batch logo processor:
- Recursively scans an input folder for images (.png/.jpg/.jpeg/.webp)
- Removes background (method: rembg or threshold)
- Produces three transparent PNG variants per input:
    <name>__a4_black.png  (solid black silhouette)
    <name>__a4_white.png  (solid white silhouette)
    <name>__a4_gray.png   (solid mid-gray silhouette)
- Places result centered on a fixed canvas (default 600x400 px) with DPI metadata (default 300)
- Scales to fit within (1 - 2*margin) of canvas width/height (default margin=0.10)
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image

SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}


def iter_images(root: Path, recursive: bool = True):
    if recursive:
        for p in root.rglob("*"):
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                yield p
    else:
        for p in root.iterdir():
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                yield p


def ensure_rgba(im: Image.Image) -> Image.Image:
    if im.mode != "RGBA":
        return im.convert("RGBA")
    return im


def remove_bg_rembg(im: Image.Image) -> Image.Image:
    """
    Uses rembg to remove background. Best general robustness for mixed backgrounds.
    """
    try:
        from rembg import remove  # type: ignore
    except Exception as e:
        raise RuntimeError(
            "rembg is not installed. Install with: pip install rembg\n"
            f"Original import error: {e}"
        )

    im = ensure_rgba(im)
    out = remove(im)  # returns PIL Image or bytes depending on version; usually PIL
    if isinstance(out, (bytes, bytearray)):
        from io import BytesIO

        out = Image.open(BytesIO(out)).convert("RGBA")
    else:
        out = ensure_rgba(out)
    return out


def _alpha_quality_score(im: Image.Image) -> float:
    """
    Lower score is better. Penalizes fuzzy masks, border leakage, and noisy fragments.
    """
    try:
        import numpy as np  # type: ignore
        import cv2  # type: ignore
    except Exception:
        # Fallback: no scoring features available, keep neutral.
        return 1.0

    im = ensure_rgba(im)
    a = np.array(im.getchannel("A"))
    h, w = a.shape[:2]
    total = max(1, h * w)
    nz = a > 0
    nz_count = int(nz.sum())
    if nz_count == 0:
        return 1e9

    coverage = nz_count / total
    semi = ((a > 0) & (a < 220)).sum() / nz_count

    border = np.concatenate([a[0, :], a[-1, :], a[:, 0], a[:, -1]])
    border_ratio = (border > 0).sum() / max(1, border.size)

    hard_mask = (a >= 24).astype(np.uint8)
    nlabels, labels, stats, _ = cv2.connectedComponentsWithStats(hard_mask, connectivity=8)
    if nlabels <= 1:
        return 1e9

    areas = stats[1:, cv2.CC_STAT_AREA]
    largest = int(areas.max()) if len(areas) else 0
    largest_ratio = largest / max(1, nz_count)

    tiny_area_cutoff = max(8, int(round(total * 0.0002)))
    tiny_pixels = int(areas[areas < tiny_area_cutoff].sum()) if len(areas) else 0
    tiny_ratio = tiny_pixels / max(1, nz_count)

    coverage_penalty = 0.0
    if coverage < 0.002 or coverage > 0.95:
        coverage_penalty = 4.0
    elif coverage > 0.70:
        coverage_penalty = 1.0

    largest_penalty = 0.0 if largest_ratio >= 0.30 else 2.0

    return (
        2.2 * float(semi)
        + 5.0 * float(border_ratio)
        + 2.5 * float(tiny_ratio)
        + coverage_penalty
        + largest_penalty
    )


def _mask_metrics(im: Image.Image) -> Dict[str, float]:
    try:
        import numpy as np  # type: ignore
        import cv2  # type: ignore
    except Exception:
        a = im.getchannel("A")
        hist = a.histogram()
        nz = sum(hist[1:])
        total = max(1, im.size[0] * im.size[1])
        return {
            "coverage": float(nz) / float(total),
            "border_ratio": 0.0,
            "largest_ratio": 1.0 if nz > 0 else 0.0,
            "has_foreground": 1.0 if nz > 0 else 0.0,
        }

    a = np.array(ensure_rgba(im).getchannel("A"))
    h, w = a.shape[:2]
    total = max(1, h * w)
    nz = a > 0
    nz_count = int(nz.sum())

    border = np.concatenate([a[0, :], a[-1, :], a[:, 0], a[:, -1]])
    border_ratio = float((border > 0).sum()) / float(max(1, border.size))

    mask = (a >= 24).astype(np.uint8)
    nlabels, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    largest = int(stats[1:, cv2.CC_STAT_AREA].max()) if nlabels > 1 else 0
    largest_ratio = float(largest) / float(max(1, nz_count))

    return {
        "coverage": float(nz_count) / float(total),
        "border_ratio": border_ratio,
        "largest_ratio": largest_ratio,
        "has_foreground": 1.0 if nz_count > 0 else 0.0,
    }


def _is_threshold_mask_acceptable(metrics: Dict[str, float]) -> bool:
    if metrics["has_foreground"] < 0.5:
        return False
    # Threshold should be used by default for logo-like inputs unless it is
    # obviously broken (empty / almost full-frame / excessive border leakage).
    if metrics["coverage"] < 0.002 or metrics["coverage"] > 0.80:
        return False
    if metrics["border_ratio"] > 0.12:
        return False
    if metrics["largest_ratio"] < 0.03:
        return False
    return True


def _try_use_existing_alpha(im: Image.Image) -> Tuple[Optional[Image.Image], Dict[str, float]]:
    """
    If source image already carries a clean alpha cutout, preserve it.
    """
    if "A" not in im.getbands():
        return None, {}

    rgba = ensure_rgba(im)
    metrics = _mask_metrics(rgba)
    if metrics["has_foreground"] < 0.5:
        return None, metrics
    if metrics["coverage"] < 0.002 or metrics["coverage"] > 0.98:
        return None, metrics
    if metrics["border_ratio"] > 0.20:
        return None, metrics
    return rgba, metrics


def remove_bg_threshold(
    im: Image.Image,
    tolerance: float = 25.0,
    border_frac: float = 0.08,
    blur_ksize: int = 3,
    morph_ksize: int = 3,
    morph_iters: int = 1,
    alpha_smooth: float = 0.0,
):
    """
    Threshold-based background removal designed for logos:
    - Estimate background color from border pixels
    - Compute color distance in LAB (perceptual-ish)
    - Build foreground mask via threshold
    - Refine with morphology
    - Return RGBA with alpha from mask

    Notes:
    - Works best when background is roughly consistent (not necessarily pure white).
    - For very complex backgrounds, prefer --method rembg.
    """
    try:
        import numpy as np  # type: ignore
        import cv2  # type: ignore
    except Exception as e:
        raise RuntimeError(
            "threshold method requires numpy and opencv-python.\n"
            "Install with: pip install numpy opencv-python\n"
            f"Original import error: {e}"
        )

    im = ensure_rgba(im)
    arr = np.array(im)  # RGBA
    rgb = arr[:, :, :3]
    h, w = rgb.shape[:2]

    # Convert to LAB for distance
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)

    # Sample border pixels to estimate background (median)
    bf = max(1, int(min(h, w) * border_frac))
    top = lab[:bf, :, :]
    bottom = lab[h - bf :, :, :]
    left = lab[:, :bf, :]
    right = lab[:, w - bf :, :]

    border_pixels = np.concatenate(
        [top.reshape(-1, 3), bottom.reshape(-1, 3), left.reshape(-1, 3), right.reshape(-1, 3)],
        axis=0,
    )
    bg = np.median(border_pixels, axis=0)  # robust against small logos touching border

    # Distance from estimated background
    dist = np.linalg.norm(lab - bg.reshape(1, 1, 3), axis=2)

    # Foreground: far enough from background
    fg = (dist >= float(tolerance)).astype(np.uint8) * 255  # 0/255 mask

    # Optional blur (smooth noise before morphology)
    if blur_ksize and blur_ksize > 1:
        k = blur_ksize if blur_ksize % 2 == 1 else blur_ksize + 1
        fg = cv2.GaussianBlur(fg, (k, k), 0)

        # Re-threshold after blur to keep sharp edges
        fg = (fg >= 128).astype(np.uint8) * 255

    # Morphology to fix pinholes / preserve thin lines
    if morph_ksize and morph_ksize > 1 and morph_iters > 0:
        k = morph_ksize
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))

        # Close small holes, then open tiny speckles (gentle)
        fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, kernel, iterations=morph_iters)
        fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, kernel, iterations=max(0, morph_iters - 1))

    alpha = fg.astype(np.uint8)

    # Optional alpha smoothing (soft edges) — keep 0 by default for logo sharpness
    if alpha_smooth and alpha_smooth > 0.0:
        k = int(max(1, round(alpha_smooth)))
        k = k if k % 2 == 1 else k + 1
        alpha = cv2.GaussianBlur(alpha, (k, k), 0).astype(np.uint8)

    out = arr.copy()
    out[:, :, 3] = alpha
    return Image.fromarray(out)


def clean_alpha_mask(
    im: Image.Image,
    alpha_floor: int = 24,
    min_component_frac: float = 0.0002,
    component_threshold: int = 24,
) -> Image.Image:
    """
    Cleanup for downstream placement:
    - drop very faint alpha haze
    - remove tiny disconnected fragments
    """
    im = ensure_rgba(im)

    try:
        import numpy as np  # type: ignore
        import cv2  # type: ignore
    except Exception:
        alpha = im.getchannel("A")
        if alpha_floor > 0:
            alpha = alpha.point(lambda p: p if p >= alpha_floor else 0)
        out = im.copy()
        out.putalpha(alpha)
        return out

    arr = np.array(im)
    alpha = arr[:, :, 3].astype(np.uint8)

    if alpha_floor > 0:
        alpha = np.where(alpha >= alpha_floor, alpha, 0).astype(np.uint8)

    mask = (alpha >= max(1, int(component_threshold))).astype(np.uint8)
    h, w = mask.shape[:2]
    # Cap min-area so high-resolution inputs do not erase legitimate thin glyphs.
    min_area_scaled = int(round(h * w * max(0.0, float(min_component_frac))))
    min_area = max(8, min(256, min_area_scaled))

    nlabels, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if nlabels > 1:
        keep = np.zeros(nlabels, dtype=np.uint8)
        for i in range(1, nlabels):
            if int(stats[i, cv2.CC_STAT_AREA]) >= min_area:
                keep[i] = 1
        keep_mask = keep[labels].astype(np.uint8)
        alpha = np.where(keep_mask > 0, alpha, 0).astype(np.uint8)

    arr[:, :, 3] = alpha
    return Image.fromarray(arr)


def pick_background_removal_auto(
    im: Image.Image,
    tolerance: float,
    border_frac: float,
    blur_ksize: int,
    morph_ksize: int,
    morph_iters: int,
    alpha_smooth: float,
    alpha_floor: int,
    min_component_frac: float,
    alpha_crop_threshold: int,
) -> Tuple[Image.Image, str]:
    errors: Dict[str, str] = {}
    try:
        threshold_cut = remove_bg_threshold(
            im,
            tolerance=tolerance,
            border_frac=border_frac,
            blur_ksize=blur_ksize,
            morph_ksize=morph_ksize,
            morph_iters=morph_iters,
            alpha_smooth=alpha_smooth,
        )
    except Exception as e:
        threshold_cut = None
        errors["threshold"] = str(e)

    if threshold_cut is not None:
        threshold_clean = clean_alpha_mask(
            threshold_cut,
            alpha_floor=alpha_floor,
            min_component_frac=min_component_frac,
            component_threshold=alpha_crop_threshold,
        )
        thr_metrics = _mask_metrics(threshold_clean)
        if _is_threshold_mask_acceptable(thr_metrics):
            return threshold_cut, "threshold"

    try:
        rembg_cut = remove_bg_rembg(im)
    except Exception as e:
        rembg_cut = None
        errors["rembg"] = str(e)

    if threshold_cut is None and rembg_cut is None:
        raise RuntimeError(
            "Both auto-method candidates failed.\n"
            + "\n".join([f"{k}: {v}" for k, v in errors.items()])
        )

    if threshold_cut is None:
        return rembg_cut, "rembg"  # type: ignore[arg-type]
    if rembg_cut is None:
        return threshold_cut, "threshold"

    # Threshold failed sanity checks, so use rembg as fallback.
    return rembg_cut, "rembg"


def alpha_crop(im: Image.Image, alpha_threshold: int = 8) -> Image.Image:
    """
    Crop to bounding box of non-transparent pixels. Helps normalize placement.
    """
    im = ensure_rgba(im)
    a = im.getchannel("A")
    bbox = a.point(lambda p: 255 if p > alpha_threshold else 0).getbbox()
    if bbox:
        return im.crop(bbox)
    return im  # fully transparent? keep as-is


def fit_center_on_canvas(
    im_rgba: Image.Image,
    canvas_w: int,
    canvas_h: int,
    margin: float,
    alpha_crop_threshold: int = 24,
    resample=Image.Resampling.LANCZOS,
):
    im_rgba = ensure_rgba(im_rgba)
    im_rgba = alpha_crop(im_rgba, alpha_threshold=alpha_crop_threshold)

    avail_w = max(1, int(round(canvas_w * (1.0 - 2.0 * margin))))
    avail_h = max(1, int(round(canvas_h * (1.0 - 2.0 * margin))))

    w, h = im_rgba.size
    if w <= 0 or h <= 0:
        # Defensive; should not happen
        return Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))

    scale = min(avail_w / w, avail_h / h)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))

    resized = im_rgba.resize((new_w, new_h), resample=resample)

    canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    x = (canvas_w - new_w) // 2
    y = (canvas_h - new_h) // 2
    canvas.alpha_composite(resized, (x, y))
    return canvas


def make_solid_variant(
    im_rgba: Image.Image,
    rgb=(0, 0, 0),
    alpha_cutoff: int = 160,
) -> Image.Image:
    """
    Convert visible pixels to a solid color while preserving alpha.
    """
    im_rgba = ensure_rgba(im_rgba)
    solid = Image.new("RGBA", im_rgba.size, (*rgb, 255))
    alpha = im_rgba.getchannel("A")
    if alpha_cutoff > 0:
        alpha = alpha.point(lambda p: 255 if p >= alpha_cutoff else 0)
    solid.putalpha(alpha)
    return solid


def process_one(
    src: Path,
    out_dir: Path,
    dpi: int,
    margin: float,
    method: str,
    canvas_w: int,
    canvas_h: int,
    # threshold params:
    tolerance: float,
    border_frac: float,
    blur_ksize: int,
    morph_ksize: int,
    morph_iters: int,
    alpha_smooth: float,
    alpha_floor: int,
    min_component_frac: float,
    alpha_crop_threshold: int,
    silhouette_alpha_cutoff: int,
):
    try:
        im = Image.open(src)

        # 1) remove background
        used_method = method
        if method == "rembg":
            cut = remove_bg_rembg(im)
        elif method == "threshold":
            cut = remove_bg_threshold(
                im,
                tolerance=tolerance,
                border_frac=border_frac,
                blur_ksize=blur_ksize,
                morph_ksize=morph_ksize,
                morph_iters=morph_iters,
                alpha_smooth=alpha_smooth,
            )
        elif method == "auto":
            cut, _ = _try_use_existing_alpha(im)
            if cut is not None:
                used_method = "source-alpha"
            else:
                cut, used_method = pick_background_removal_auto(
                    im,
                    tolerance=tolerance,
                    border_frac=border_frac,
                    blur_ksize=blur_ksize,
                    morph_ksize=morph_ksize,
                    morph_iters=morph_iters,
                    alpha_smooth=alpha_smooth,
                    alpha_floor=alpha_floor,
                    min_component_frac=min_component_frac,
                    alpha_crop_threshold=alpha_crop_threshold,
                )
        else:
            raise ValueError(f"Unknown method: {method}")

        cleanup_alpha_floor = alpha_floor
        cleanup_component_threshold = alpha_crop_threshold
        crop_alpha_threshold = alpha_crop_threshold
        output_alpha_cutoff = silhouette_alpha_cutoff
        if used_method == "source-alpha":
            # Preserve anti-aliased edges when input already has a valid alpha mask.
            cleanup_alpha_floor = min(alpha_floor, 1)
            cleanup_component_threshold = min(alpha_crop_threshold, 8)
            crop_alpha_threshold = 1
            output_alpha_cutoff = 0

        cut = clean_alpha_mask(
            cut,
            alpha_floor=cleanup_alpha_floor,
            min_component_frac=min_component_frac,
            component_threshold=cleanup_component_threshold,
        )

        # 2) fit on canvas
        placed = fit_center_on_canvas(
            cut,
            canvas_w=canvas_w,
            canvas_h=canvas_h,
            margin=margin,
            alpha_crop_threshold=crop_alpha_threshold,
        )

        # 3) create black/white/gray silhouettes
        black = make_solid_variant(
            placed, rgb=(0, 0, 0), alpha_cutoff=output_alpha_cutoff
        )
        white = make_solid_variant(
            placed, rgb=(255, 255, 255), alpha_cutoff=output_alpha_cutoff
        )
        gray = make_solid_variant(
            placed, rgb=(128, 128, 128), alpha_cutoff=output_alpha_cutoff
        )

        # 4) save
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = src.stem
        out_black = out_dir / f"{stem}__a4_black.png"
        out_white = out_dir / f"{stem}__a4_white.png"
        out_gray = out_dir / f"{stem}__a4_gray.png"

        # DPI metadata for PNG
        black.save(out_black, format="PNG", dpi=(dpi, dpi), optimize=True)
        white.save(out_white, format="PNG", dpi=(dpi, dpi), optimize=True)
        gray.save(out_gray, format="PNG", dpi=(dpi, dpi), optimize=True)

        msg = None
        if method == "auto":
            msg = f"[AUTO] selected: {used_method}"
        return True, msg
    except Exception as e:
        return False, f"{src}: {e}"


def main():
    default_input = os.path.expanduser("~/Downloads/Logos")
    parser = argparse.ArgumentParser(
        description="Batch-process logo images into transparent black/white PNG silhouettes on a fixed canvas."
    )
    parser.add_argument("--input", type=str, default=default_input, help="Input folder path")
    parser.add_argument("--dpi", type=int, default=300, help="DPI metadata for output PNGs")
    parser.add_argument("--margin", type=float, default=0.10, help="Margin fraction (e.g., 0.10 = 10%%)")
    parser.add_argument("--method", choices=["auto", "rembg", "threshold"], default="auto",
                        help="Background removal method")
    parser.add_argument("--recursive", action="store_true", help="Recursively process subfolders")

    # Canvas settings
    parser.add_argument("--canvas", type=str, default="600x400",
                        help="Canvas size as WxH in pixels (default 600x400)")

    # Threshold method tuning (only used if --method threshold)
    parser.add_argument("--tolerance", type=float, default=25.0,
                        help="Color-distance tolerance in LAB; higher keeps more pixels as background")
    parser.add_argument("--border-frac", type=float, default=0.08,
                        help="Border fraction used to sample background color (0.05-0.15 typical)")
    parser.add_argument("--blur-ksize", type=int, default=3,
                        help="Gaussian blur kernel size (odd). 0/1 disables.")
    parser.add_argument("--morph-ksize", type=int, default=3,
                        help="Morphology kernel size (>=2). 0/1 disables.")
    parser.add_argument("--morph-iters", type=int, default=1,
                        help="Morphology iterations (1-2 typical).")
    parser.add_argument("--alpha-smooth", type=float, default=0.0,
                        help="Optional alpha smoothing kernel size (0 disables).")
    parser.add_argument(
        "--alpha-floor",
        type=int,
        default=24,
        help="Drop very faint alpha below this value before placement (0 disables).",
    )
    parser.add_argument(
        "--min-component-frac",
        type=float,
        default=0.0002,
        help="Minimum connected-component area as fraction of image area.",
    )
    parser.add_argument(
        "--crop-alpha-threshold",
        type=int,
        default=24,
        help="Alpha threshold used for auto-crop bounding box.",
    )
    parser.add_argument(
        "--silhouette-alpha-cutoff",
        type=int,
        default=0,
        help="Alpha cutoff for final silhouettes (0 keeps antialiasing; higher = crisper).",
    )

    args = parser.parse_args()

    in_dir = Path(os.path.expanduser(args.input)).resolve()
    if not in_dir.exists() or not in_dir.is_dir():
        print(f"[ERROR] Input folder not found: {in_dir}", file=sys.stderr)
        sys.exit(2)

    try:
        canvas_w, canvas_h = args.canvas.lower().split("x")
        canvas_w, canvas_h = int(canvas_w), int(canvas_h)
    except Exception:
        print("[ERROR] --canvas must be like 600x400", file=sys.stderr)
        sys.exit(2)

    out_dir = in_dir / "output"

    files = [
        p
        for p in iter_images(in_dir, recursive=args.recursive)
        if not p.is_relative_to(out_dir)
    ]
    if not files:
        print(f"[INFO] No supported images found in: {in_dir}")
        sys.exit(0)

    ok = 0
    fail = 0
    failures = []

    print(f"[INFO] Input:  {in_dir}")
    print(f"[INFO] Output: {out_dir}")
    print(f"[INFO] Files:  {len(files)}")
    print(f"[INFO] Method: {args.method}")
    print("")

    for i, src in enumerate(files, start=1):
        rel = src.relative_to(in_dir)
        print(f"[{i}/{len(files)}] Processing: {rel}")
        success, detail = process_one(
            src=src,
            out_dir=out_dir,
            dpi=args.dpi,
            margin=args.margin,
            method=args.method,
            canvas_w=canvas_w,
            canvas_h=canvas_h,
            tolerance=args.tolerance,
            border_frac=args.border_frac,
            blur_ksize=args.blur_ksize,
            morph_ksize=args.morph_ksize,
            morph_iters=args.morph_iters,
            alpha_smooth=args.alpha_smooth,
            alpha_floor=args.alpha_floor,
            min_component_frac=args.min_component_frac,
            alpha_crop_threshold=args.crop_alpha_threshold,
            silhouette_alpha_cutoff=args.silhouette_alpha_cutoff,
        )
        if success:
            ok += 1
            if detail:
                print(f"    {detail}")
        else:
            fail += 1
            failures.append(detail)
            print(f"    [FAIL] {detail}")

    print("\n=== Summary ===")
    print(f"Processed: {len(files)}")
    print(f"Success:   {ok}")
    print(f"Failures:  {fail}")

    if failures:
        print("\nFailures detail:")
        for f in failures:
            print(f" - {f}")

    # exit non-zero if failures
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
