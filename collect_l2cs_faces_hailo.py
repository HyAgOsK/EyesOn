from __future__ import annotations

import argparse
import time
from pathlib import Path

import cv2

from hailo_utils import HailoAppState, HailoDetectionRunner, FaceDetection, pick_largest_face


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Collect face crops with the Hailo face detector for L2CS calibration.")
    parser.add_argument("--input", default="rpi", help="Hailo input source: rpi, usb, or /dev/videoX")
    parser.add_argument("--hef", default=None, help="Face detection HEF path")
    parser.add_argument("--labels-json", default=None, help="Labels JSON path for the HEF")
    parser.add_argument("--face-label", default="face", help="Label name produced by the Hailo detector")
    parser.add_argument("--min-confidence", default=0.4, type=float)
    parser.add_argument("--video-width", default=640, type=int)
    parser.add_argument("--video-height", default=480, type=int)
    parser.add_argument("--output-dir", default="models/l2cs_face_crops")
    parser.add_argument("--count", default=512, type=int)
    parser.add_argument("--interval", default=0.12, type=float, help="Minimum seconds between saved crops")
    parser.add_argument("--padding", default=0.15, type=float, help="Extra face-box padding ratio")
    return parser.parse_args()


def padded_bbox(bbox: tuple[int, int, int, int], width: int, height: int, padding: float) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = bbox
    box_w = x2 - x1
    box_h = y2 - y1
    pad_x = int(box_w * padding)
    pad_y = int(box_h * padding)
    return (
        max(0, x1 - pad_x),
        max(0, y1 - pad_y),
        min(width, x2 + pad_x),
        min(height, y2 + pad_y),
    )


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    last_save = 0.0
    saved = 0

    def frame_handler(frame_bgr, faces: list[FaceDetection], state: HailoAppState):
        nonlocal last_save, saved
        if saved >= args.count:
            return frame_bgr

        now = time.time()
        if now - last_save < args.interval:
            return frame_bgr

        face = pick_largest_face(faces)
        if face is None:
            return frame_bgr

        height, width = frame_bgr.shape[:2]
        x1, y1, x2, y2 = padded_bbox(face.bbox, width, height, args.padding)
        crop = frame_bgr[y1:y2, x1:x2]
        if crop.size == 0:
            return frame_bgr

        path = output_dir / f"face_{saved:05d}.jpg"
        cv2.imwrite(str(path), crop)
        saved += 1
        last_save = now
        print(f"Saved {saved}/{args.count}: {path}", flush=True)
        return frame_bgr

    runner = HailoDetectionRunner(
        input_source=args.input,
        hef_path=args.hef,
        labels_json=args.labels_json,
        face_label=args.face_label,
        min_confidence=args.min_confidence,
        frame_width=args.video_width,
        frame_height=args.video_height,
        frame_handler=frame_handler,
        show_fps=False,
    )
    runner.start()

    while saved < args.count:
        if runner.error is not None:
            raise RuntimeError("Hailo face detector failed while collecting crops.") from runner.error
        time.sleep(0.1)

    print(f"Done. Saved {saved} face crops to {output_dir}")


if __name__ == "__main__":
    main()
