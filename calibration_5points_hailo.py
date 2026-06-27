from __future__ import annotations

import argparse
import csv
import pathlib
import threading
import time

import cv2
import numpy as np
import pygame

from hailo_utils import HailoDetectionRunner, pick_largest_face


def calculate_positions(width=1920, height=1080, radius=50):
    return [
        (radius, radius),
        (width - radius, radius),
        (radius, height - radius),
        (width - radius, height - radius),
        (width // 2, height // 2),
    ]


def stable_window(values):
    if not values:
        return values
    size = len(values)
    start = (2 * size) // 5
    end = (4 * size) // 5
    return values[start:end] if end > start else values


class Session:
    def __init__(self, width, height, radius, point_seconds, output_csv):
        self.positions = calculate_positions(width, height, radius)
        self.point_seconds = point_seconds
        self.output_csv = output_csv
        self.ready_event = threading.Event()
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.active_index = None
        self.pitch_samples = []
        self.yaw_samples = []
        self.results = []
        self.frame_index = 0

    def begin_point(self, index):
        with self.lock:
            self.active_index = index
            self.pitch_samples.clear()
            self.yaw_samples.clear()

    def add_sample(self, pitch, yaw):
        with self.lock:
            if self.active_index is None:
                return
            self.pitch_samples.append(pitch)
            self.yaw_samples.append(yaw)

    def finish_point(self):
        with self.lock:
            if self.active_index is None:
                return
            pitch_values = stable_window(self.pitch_samples)
            yaw_values = stable_window(self.yaw_samples)
            position = self.positions[self.active_index]
            pitch_mean = float(np.mean(pitch_values)) if pitch_values else float("nan")
            yaw_mean = float(np.mean(yaw_values)) if yaw_values else float("nan")
            print(
                f"Point {self.active_index + 1}/5: samples={len(self.pitch_samples)} "
                f"pitch={pitch_mean:.4f} yaw={yaw_mean:.4f}",
                flush=True,
            )
            self.results.append((pitch_mean, yaw_mean, position[0], position[1]))
            self.active_index = None

    def write_output(self):
        with open(self.output_csv, "w", newline="") as file_handle:
            csv.writer(file_handle).writerows(self.results)


def calibration_ui(session, width, height, radius):
    pygame.init()
    screen = pygame.display.set_mode((width, height), pygame.FULLSCREEN)
    session.ready_event.wait()
    for index, position in enumerate(session.positions):
        session.begin_point(index)
        screen.fill((0, 0, 0))
        pygame.draw.circle(screen, (255, 255, 255), position, radius)
        pygame.display.flip()
        time.sleep(session.point_seconds)
        session.finish_point()
    session.write_output()
    session.stop_event.set()
    pygame.quit()


def parse_args():
    parser = argparse.ArgumentParser(description="Five-point calibration using Hailo face detection.")
    parser.add_argument("--input", default="usb")
    parser.add_argument("--hef", "--hef-path", dest="hef", default=None)
    parser.add_argument("--labels-json", default=None)
    parser.add_argument("--face-label", default="face")
    parser.add_argument("--min-confidence", default=0.4, type=float)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--arch", default="ResNet50")
    parser.add_argument("--gaze-backend", default="auto", choices=("auto", "onnx", "torch", "hailo"))
    parser.add_argument("--gaze-onnx", default="models/l2cs_gaze360_resnet50.onnx")
    parser.add_argument("--onnx-threads", default=2, type=int)
    parser.add_argument("--gaze-hef", default=None)
    parser.add_argument("--video-width", default=640, type=int)
    parser.add_argument("--video-height", default=480, type=int)
    parser.add_argument("--frame-rate", default=15, type=int)
    parser.add_argument("--gaze-every", default=3, type=int)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--show-fps", action="store_true")
    parser.add_argument("--screen-width", default=1920, type=int)
    parser.add_argument("--screen-height", default=1080, type=int)
    parser.add_argument("--radius", default=50, type=int)
    parser.add_argument("--point-seconds", default=15.0, type=float)
    parser.add_argument("--output-csv", default="avaliacoes/luiz/calib_file_5points.csv")
    return parser.parse_args()


def create_gaze_pipeline(args):
    if args.gaze_hef or args.gaze_backend == "hailo":
        if not args.gaze_hef:
            raise ValueError("--gaze-backend hailo requires --gaze-hef")
        from l2cs_hailo import HailoL2CSGaze

        print(f"Using Hailo L2CS gaze HEF: {args.gaze_hef}", flush=True)
        return HailoL2CSGaze(args.gaze_hef)

    onnx_path = pathlib.Path(args.gaze_onnx)
    if args.gaze_backend in ("auto", "onnx") and onnx_path.exists():
        from l2cs_onnx import OnnxL2CSGaze

        print(f"Using ONNX Runtime L2CS gaze: {onnx_path}", flush=True)
        return OnnxL2CSGaze(onnx_path, threads=args.onnx_threads)

    if args.gaze_backend == "onnx":
        raise FileNotFoundError(f"ONNX gaze model not found: {onnx_path}")

    import torch
    from l2cs import Pipeline

    device = torch.device(
        "cpu"
        if not args.device.lower().startswith("cuda") or not torch.cuda.is_available()
        else "cuda"
    )
    print("Using PyTorch L2CS gaze (.pkl)", flush=True)
    return Pipeline(
        weights=pathlib.Path.cwd() / "models" / "L2CSNet_gaze360.pkl",
        arch=args.arch,
        device=device,
        include_detector=False,
    )


def main():
    args = parse_args()
    output = pathlib.Path(args.output_csv)
    output.parent.mkdir(parents=True, exist_ok=True)
    gaze = create_gaze_pipeline(args)
    session = Session(
        args.screen_width,
        args.screen_height,
        args.radius,
        args.point_seconds,
        str(output),
    )

    def frame_handler(frame_bgr, faces, _state):
        largest_face = pick_largest_face(faces)
        if largest_face is None:
            return frame_bgr

        session.frame_index += 1
        if session.frame_index % max(1, args.gaze_every) != 0:
            return frame_bgr

        x1, y1, x2, y2 = largest_face.bbox
        face_crop = frame_bgr[y1:y2, x1:x2]
        if face_crop.size == 0:
            return frame_bgr

        face_rgb = cv2.cvtColor(face_crop, cv2.COLOR_BGR2RGB)
        pitch, yaw = gaze.predict_gaze(face_rgb)
        session.add_sample(float(pitch[0]), float(yaw[0]))
        session.ready_event.set()
        return frame_bgr

    ui_thread = threading.Thread(
        target=calibration_ui,
        args=(session, args.screen_width, args.screen_height, args.radius),
        daemon=True,
    )
    ui_thread.start()

    runner = HailoDetectionRunner(
        input_source=args.input,
        hef_path=args.hef,
        labels_json=args.labels_json,
        face_label=args.face_label,
        min_confidence=args.min_confidence,
        frame_width=args.video_width,
        frame_height=args.video_height,
        frame_handler=frame_handler,
        show_fps=args.show_fps,
        display=args.preview,
        frame_rate=args.frame_rate,
    )
    runner.start()

    if not session.ready_event.wait(timeout=15.0):
        if runner.error is not None:
            raise RuntimeError("Hailo pipeline failed before first frame.") from runner.error
        raise RuntimeError("Timed out waiting for first frame from Hailo pipeline.")

    try:
        while not session.stop_event.is_set():
            if runner.error is not None:
                raise RuntimeError("Hailo pipeline failed during calibration.") from runner.error
            time.sleep(0.1)
    finally:
        cv2.destroyAllWindows()

    print("Calibration saved to:", output)
    print("Collected points:", session.results)


if __name__ == "__main__":
    main()
