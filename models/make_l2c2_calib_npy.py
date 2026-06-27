from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np


VALID_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a Hailo calibration NPY from face crops.")
    parser.add_argument("input_dir", type=Path, help="Directory with face crop images")
    parser.add_argument("output_npy", type=Path, help="Output .npy path")
    parser.add_argument("--size", type=int, default=224, help="Target square size")
    parser.add_argument("--limit", type=int, default=0, help="Optional max number of images; 0 means all")
    parser.add_argument(
        "--dtype",
        choices=("float32", "uint8"),
        default="float32",
        help="Output array dtype. For on-chip normalization, raw float32 0..255 is a practical default.",
    )
    return parser.parse_args()


def iter_images(root: Path) -> list[Path]:
    paths = [path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in VALID_SUFFIXES]
    return sorted(paths)


def main() -> None:
    args = parse_args()
    image_paths = iter_images(args.input_dir)
    if args.limit > 0:
        image_paths = image_paths[: args.limit]

    if not image_paths:
        raise RuntimeError(f"No images found in {args.input_dir}")

    items: list[np.ndarray] = []
    for image_path in image_paths:
        image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
        if image is None:
            continue
        image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        image = cv2.resize(image, (args.size, args.size), interpolation=cv2.INTER_AREA)
        if args.dtype == "float32":
            image = image.astype(np.float32)
        else:
            image = image.astype(np.uint8)
        items.append(image)

    if not items:
        raise RuntimeError("No valid images could be decoded.")

    calib = np.stack(items, axis=0)
    args.output_npy.parent.mkdir(parents=True, exist_ok=True)
    np.save(args.output_npy, calib)
    print(f"Saved calibration set to: {args.output_npy}")
    print(f"Shape: {calib.shape}")
    print(f"Dtype: {calib.dtype}")
    print(f"Value range: min={calib.min()} max={calib.max()}")


if __name__ == "__main__":
    main()
