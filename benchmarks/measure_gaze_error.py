from __future__ import annotations

import argparse
import csv
import math
import pathlib
import re
import sys
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_RESULTS_DIR = PROJECT_ROOT / "benchmarks" / "results"
RAW_COLUMNS = [
    "timestamp",
    "target_id",
    "x_target",
    "y_target",
    "x_pred",
    "y_pred",
    "pixel_error",
]
SUMMARY_COLUMNS = [
    "number_of_samples",
    "mae_pixels",
    "rmse_pixels",
    "median_error_pixels",
    "std_error_pixels",
    "min_error_pixels",
    "max_error_pixels",
    "p95_error_pixels",
]


@dataclass(frozen=True)
class Target:
    target_id: str
    x_target: float
    y_target: float
    duration_seconds: float
    discard_seconds: float


@dataclass(frozen=True)
class GazeSample:
    timestamp: float
    target_id: str
    x_target: float
    y_target: float
    x_pred: float
    y_pred: float
    pixel_error: float


class GazeProjector:
    """Same pitch/yaw-to-screen homography used by demo3_hailo.py."""

    def __init__(
        self,
        calibration_data: np.ndarray,
        screen_width: int,
        screen_height: int,
    ) -> None:
        gaze_points = calibration_data[:, :2].astype(np.float32)
        if calibration_data.shape[1] >= 4 and np.isfinite(calibration_data[:, 2:4]).all():
            screen_points = calibration_data[:, 2:4].astype(np.float32)
        else:
            gaze_points = gaze_points[:4]
            screen_points = np.array(
                [
                    [0, 0],
                    [screen_width, 0],
                    [0, screen_height],
                    [screen_width, screen_height],
                ],
                dtype=np.float32,
            )

        self.transform, status = cv2.findHomography(gaze_points, screen_points, method=0)
        if self.transform is None or status is None or int(status.sum()) < 4:
            raise ValueError(
                "Could not build the gaze calibration homography. "
                "Run the EyesOn calibration again."
            )
        self.screen_width = screen_width
        self.screen_height = screen_height

    def project(self, pitch: float, yaw: float) -> tuple[float, float]:
        gaze_point = np.array([[[pitch, yaw]]], dtype=np.float32)
        screen_point = cv2.perspectiveTransform(gaze_point, self.transform)[0, 0]
        x_pred = float(np.clip(screen_point[0], 0, self.screen_width))
        y_pred = float(np.clip(screen_point[1], 0, self.screen_height))
        return x_pred, y_pred


class BenchmarkState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.prediction_ready = threading.Event()
        self.active_target: Target | None = None
        self.target_started_at = 0.0
        self.target_sample_start_index = 0
        self.samples: list[GazeSample] = []
        self.frame_index = 0

    def start_target(self, target: Target) -> None:
        with self.lock:
            self.active_target = target
            self.target_started_at = time.monotonic()
            self.target_sample_start_index = len(self.samples)

    def stop_target(self) -> int:
        with self.lock:
            had_active_target = self.active_target is not None
            self.active_target = None
            if not had_active_target:
                return 0
            return len(self.samples) - self.target_sample_start_index

    def add_prediction(self, x_pred: float, y_pred: float) -> None:
        self.prediction_ready.set()
        with self.lock:
            target = self.active_target
            if target is None:
                return
            elapsed = time.monotonic() - self.target_started_at
            if elapsed < target.discard_seconds or elapsed > target.duration_seconds:
                return

            pixel_error = math.hypot(
                x_pred - target.x_target,
                y_pred - target.y_target,
            )
            self.samples.append(
                GazeSample(
                    timestamp=time.time(),
                    target_id=target.target_id,
                    x_target=target.x_target,
                    y_target=target.y_target,
                    x_pred=x_pred,
                    y_pred=y_pred,
                    pixel_error=pixel_error,
                )
            )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure EyesOn gaze error against known screen targets."
    )
    parser.add_argument("--targets", required=True, help="CSV containing benchmark targets")
    parser.add_argument("--screen-width", default=1920, type=int)
    parser.add_argument("--screen-height", default=1080, type=int)
    parser.add_argument(
        "--calibration-file",
        default="avaliacoes/luiz/calib_file.csv",
    )
    parser.add_argument("--results-dir", default=str(DEFAULT_RESULTS_DIR))
    parser.add_argument(
        "--run-name",
        default=None,
        help="Optional suffix for result filenames, for example: 4points",
    )
    parser.add_argument("--input", default="usb")
    parser.add_argument("--hef", "--hef-path", dest="hef", default="scrfd_2.5g")
    parser.add_argument("--labels-json", default=None)
    parser.add_argument("--face-label", default="face")
    parser.add_argument("--min-confidence", default=0.4, type=float)
    parser.add_argument(
        "--gaze-backend",
        default="onnx",
        choices=("onnx", "torch", "hailo"),
    )
    parser.add_argument("--gaze-onnx", default="models/l2cs_gaze360_resnet50.onnx")
    parser.add_argument("--onnx-threads", default=2, type=int)
    parser.add_argument("--gaze-hef", default=None)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--arch", default="ResNet50")
    parser.add_argument("--video-width", default=640, type=int)
    parser.add_argument("--video-height", default=480, type=int)
    parser.add_argument("--frame-rate", default=15, type=int)
    parser.add_argument("--gaze-every", default=2, type=int)
    parser.add_argument("--target-radius", default=28, type=int)
    return parser.parse_args()


def resolve_path(path_value: str) -> pathlib.Path:
    path = pathlib.Path(path_value)
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path


def result_paths(
    results_dir: pathlib.Path,
    run_name: str | None,
) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    if run_name is None:
        return (
            results_dir / "gaze_error_raw.csv",
            results_dir / "gaze_error_summary.csv",
            results_dir / "latex_table_error.tex",
        )

    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_name):
        raise ValueError("--run-name may contain only letters, numbers, '_' and '-'")
    return (
        results_dir / f"gaze_error_{run_name}_raw.csv",
        results_dir / f"gaze_error_{run_name}_summary.csv",
        results_dir / f"latex_table_error_{run_name}.tex",
    )


def load_targets(path: pathlib.Path, screen_width: int, screen_height: int) -> list[Target]:
    targets = []
    with path.open(newline="") as file_handle:
        reader = csv.DictReader(file_handle)
        expected = [
            "target_id",
            "x_target",
            "y_target",
            "duration_seconds",
            "discard_seconds",
        ]
        if reader.fieldnames != expected:
            raise ValueError(
                f"Invalid target CSV header in {path}. Expected: {','.join(expected)}"
            )

        target_ids = set()
        for line_number, row in enumerate(reader, start=2):
            try:
                target = Target(
                    target_id=row["target_id"].strip(),
                    x_target=float(row["x_target"]),
                    y_target=float(row["y_target"]),
                    duration_seconds=float(row["duration_seconds"]),
                    discard_seconds=float(row["discard_seconds"]),
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid target at {path}:{line_number}") from exc

            if not target.target_id:
                raise ValueError(f"Empty target_id at {path}:{line_number}")
            if target.target_id in target_ids:
                raise ValueError(f"Duplicate target_id at {path}:{line_number}")
            target_ids.add(target.target_id)
            if not 0 <= target.x_target < screen_width:
                raise ValueError(f"x_target outside screen at {path}:{line_number}")
            if not 0 <= target.y_target < screen_height:
                raise ValueError(f"y_target outside screen at {path}:{line_number}")
            if target.duration_seconds <= 0:
                raise ValueError(f"duration_seconds must be positive at {path}:{line_number}")
            if not 0 <= target.discard_seconds < target.duration_seconds:
                raise ValueError(
                    f"discard_seconds must be in [0, duration_seconds) at {path}:{line_number}"
                )
            targets.append(target)

    if not targets:
        raise ValueError(f"No targets found in {path}")
    return targets


def load_calibration(path: pathlib.Path) -> np.ndarray:
    rows = []
    with path.open(newline="") as file_handle:
        for row in csv.reader(file_handle):
            if row:
                rows.append([float(value) for value in row])
    data = np.asarray(rows, dtype=np.float32)
    if data.ndim != 2 or data.shape[0] < 4 or data.shape[1] < 2:
        raise ValueError(f"Invalid calibration file: {path}")
    if not np.isfinite(data).all():
        raise ValueError(f"Calibration contains NaN or infinite values: {path}")
    return data


def create_gaze_pipeline(args: argparse.Namespace):
    if args.gaze_backend == "hailo":
        if not args.gaze_hef:
            raise ValueError("--gaze-backend hailo requires --gaze-hef")
        from l2cs_hailo import HailoL2CSGaze

        print(f"Using Hailo gaze model: {args.gaze_hef}", flush=True)
        return HailoL2CSGaze(args.gaze_hef)

    if args.gaze_backend == "onnx":
        from l2cs_onnx import OnnxL2CSGaze

        onnx_path = resolve_path(args.gaze_onnx)
        print(f"Using ONNX gaze model: {onnx_path}", flush=True)
        return OnnxL2CSGaze(onnx_path, threads=args.onnx_threads)

    import torch
    from l2cs import Pipeline

    device_name = args.device.lower()
    if device_name.startswith("cuda") and not torch.cuda.is_available():
        device_name = "cpu"
    device = torch.device("cuda" if device_name.startswith("cuda") else "cpu")
    weights = PROJECT_ROOT / "models" / "L2CSNet_gaze360.pkl"
    print(f"Using PyTorch gaze model: {weights}", flush=True)
    return Pipeline(
        weights=weights,
        arch=args.arch,
        device=device,
        include_detector=False,
    )


def compute_summary(samples: list[GazeSample]) -> dict[str, float | int]:
    if not samples:
        raise ValueError("No valid gaze samples were collected; metrics cannot be computed.")
    errors = np.asarray([sample.pixel_error for sample in samples], dtype=np.float64)
    return {
        "number_of_samples": int(errors.size),
        "mae_pixels": float(np.mean(errors)),
        "rmse_pixels": float(np.sqrt(np.mean(np.square(errors)))),
        "median_error_pixels": float(np.median(errors)),
        "std_error_pixels": float(np.std(errors)),
        "min_error_pixels": float(np.min(errors)),
        "max_error_pixels": float(np.max(errors)),
        "p95_error_pixels": float(np.percentile(errors, 95)),
    }


def write_raw_results(path: pathlib.Path, samples: list[GazeSample]) -> None:
    with path.open("w", newline="") as file_handle:
        writer = csv.DictWriter(file_handle, fieldnames=RAW_COLUMNS)
        writer.writeheader()
        for sample in samples:
            writer.writerow(
                {
                    "timestamp": f"{sample.timestamp:.6f}",
                    "target_id": sample.target_id,
                    "x_target": f"{sample.x_target:.6f}",
                    "y_target": f"{sample.y_target:.6f}",
                    "x_pred": f"{sample.x_pred:.6f}",
                    "y_pred": f"{sample.y_pred:.6f}",
                    "pixel_error": f"{sample.pixel_error:.6f}",
                }
            )


def write_summary(path: pathlib.Path, summary: dict[str, float | int]) -> None:
    with path.open("w", newline="") as file_handle:
        writer = csv.DictWriter(file_handle, fieldnames=SUMMARY_COLUMNS)
        writer.writeheader()
        writer.writerow(
            {
                key: value if key == "number_of_samples" else f"{float(value):.6f}"
                for key, value in summary.items()
            }
        )


def write_latex_table(path: pathlib.Path, summary: dict[str, float | int]) -> None:
    rows = [
        ("MAE (pixels)", summary["mae_pixels"]),
        ("RMSE (pixels)", summary["rmse_pixels"]),
        ("Median error (pixels)", summary["median_error_pixels"]),
        ("Standard deviation (pixels)", summary["std_error_pixels"]),
        ("Minimum error (pixels)", summary["min_error_pixels"]),
        ("Maximum error (pixels)", summary["max_error_pixels"]),
        ("P95 error (pixels)", summary["p95_error_pixels"]),
    ]
    lines = [
        r"\begin{table}[!t]",
        r"\centering",
        r"\caption{Gaze estimation error of the EyesOn system.}",
        r"\label{tab:gaze_error}",
        r"\begin{tabular}{lc}",
        r"\hline",
        r"\textbf{Metric} & \textbf{Value} \\",
        r"\hline",
    ]
    lines.extend(f"{label} & {float(value):.2f} \\\\" for label, value in rows)
    lines.extend(
        [
            r"\hline",
            r"\end{tabular}",
            r"\end{table}",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def draw_target(screen, pygame, target: Target, radius: int) -> None:
    screen.fill((0, 0, 0))
    center = (int(round(target.x_target)), int(round(target.y_target)))
    pygame.draw.circle(screen, (255, 255, 255), center, radius, width=3)
    pygame.draw.circle(screen, (255, 64, 64), center, max(4, radius // 4))
    pygame.display.flip()


def wait_for_duration(
    duration_seconds: float,
    runner,
    pygame,
) -> bool:
    deadline = time.monotonic() + duration_seconds
    while time.monotonic() < deadline:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.KEYDOWN and event.key in (pygame.K_ESCAPE, pygame.K_q):
                return False
        if runner.error is not None:
            raise RuntimeError("Hailo pipeline failed during benchmark.") from runner.error
        time.sleep(0.01)
    return True


def run_benchmark(args: argparse.Namespace) -> list[GazeSample]:
    import pygame

    from hailo_utils import HailoDetectionRunner, pick_largest_face

    targets_path = resolve_path(args.targets)
    calibration_path = resolve_path(args.calibration_file)
    targets = load_targets(targets_path, args.screen_width, args.screen_height)
    calibration = load_calibration(calibration_path)
    projector = GazeProjector(calibration, args.screen_width, args.screen_height)
    gaze_pipeline = create_gaze_pipeline(args)
    state = BenchmarkState()

    def frame_handler(frame_bgr, faces, _hailo_state):
        largest_face = pick_largest_face(faces)
        if largest_face is None:
            return frame_bgr

        state.frame_index += 1
        if state.frame_index % max(1, args.gaze_every) != 0:
            return frame_bgr

        x1, y1, x2, y2 = largest_face.bbox
        face_crop = frame_bgr[y1:y2, x1:x2]
        if face_crop.size == 0:
            return frame_bgr

        face_rgb = cv2.cvtColor(face_crop, cv2.COLOR_BGR2RGB)
        pitch, yaw = gaze_pipeline.predict_gaze(face_rgb)
        x_pred, y_pred = projector.project(float(pitch[0]), float(yaw[0]))
        state.add_prediction(x_pred, y_pred)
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
        display=False,
        frame_rate=args.frame_rate,
    )
    runner.start()

    pygame.init()
    screen = pygame.display.set_mode(
        (args.screen_width, args.screen_height),
        pygame.FULLSCREEN,
    )
    screen.fill((0, 0, 0))
    pygame.display.flip()

    try:
        if not state.prediction_ready.wait(timeout=20.0):
            if runner.error is not None:
                raise RuntimeError("Hailo pipeline failed before first prediction.") from runner.error
            raise RuntimeError(
                "Timed out waiting for the first gaze prediction. "
                "Check the camera, face detection and model paths."
            )

        for index, target in enumerate(targets, start=1):
            print(
                f"Target {index}/{len(targets)} id={target.target_id} "
                f"at ({target.x_target:.0f}, {target.y_target:.0f})",
                flush=True,
            )
            draw_target(screen, pygame, target, args.target_radius)
            state.start_target(target)
            completed = wait_for_duration(target.duration_seconds, runner, pygame)
            sample_count = state.stop_target()
            print(f"  collected samples: {sample_count}", flush=True)
            if not completed:
                print("Benchmark interrupted by user.", flush=True)
                break
    finally:
        runner.stop()
        pygame.quit()

    with state.lock:
        return list(state.samples)


def main() -> None:
    args = parse_args()
    results_dir = resolve_path(args.results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    samples = run_benchmark(args)
    raw_path, summary_path, latex_path = result_paths(results_dir, args.run_name)

    write_raw_results(raw_path, samples)
    summary = compute_summary(samples)
    write_summary(summary_path, summary)
    write_latex_table(latex_path, summary)

    print(f"Raw samples: {raw_path}", flush=True)
    print(f"Summary: {summary_path}", flush=True)
    print(f"LaTeX table: {latex_path}", flush=True)
    print(
        f"Samples={summary['number_of_samples']} "
        f"MAE={summary['mae_pixels']:.2f}px "
        f"RMSE={summary['rmse_pixels']:.2f}px",
        flush=True,
    )


if __name__ == "__main__":
    main()
