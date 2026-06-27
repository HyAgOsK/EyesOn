from __future__ import annotations

import argparse
import csv
import math
import pathlib
import sys
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np


PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from benchmarks.measure_gaze_error import (  # noqa: E402
    GazeProjector,
    create_gaze_pipeline,
    load_calibration,
    resolve_path,
)


DEFAULT_TARGETS_PATH = PROJECT_ROOT / "benchmarks" / "targets_4regions.csv"
DEFAULT_RESULTS_DIR = PROJECT_ROOT / "benchmarks" / "results"
REGION_ORDER = ("top_left", "top_right", "bottom_left", "bottom_right")
REGION_LABELS = {
    "top_left": "Top-left",
    "top_right": "Top-right",
    "bottom_left": "Bottom-left",
    "bottom_right": "Bottom-right",
}
RAW_COLUMNS = [
    "timestamp",
    "target_id",
    "region_name",
    "x_target",
    "y_target",
    "x_pred",
    "y_pred",
    "pixel_error",
    "predicted_region",
    "region_hit",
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
    "region_accuracy_percent",
]
BY_REGION_COLUMNS = [
    "region_name",
    "samples",
    "mae_pixels",
    "rmse_pixels",
    "median_error_pixels",
    "p95_error_pixels",
    "region_accuracy_percent",
]


@dataclass(frozen=True)
class RegionTarget:
    target_id: str
    region_name: str
    x_target: float
    y_target: float
    duration_seconds: float
    discard_seconds: float


@dataclass(frozen=True)
class RegionSample:
    timestamp: float
    target_id: str
    region_name: str
    x_target: float
    y_target: float
    x_pred: float
    y_pred: float
    pixel_error: float
    predicted_region: str
    region_hit: bool


class RegionBenchmarkState:
    def __init__(self, screen_width: int, screen_height: int) -> None:
        self.screen_width = screen_width
        self.screen_height = screen_height
        self.lock = threading.Lock()
        self.prediction_ready = threading.Event()
        self.active_target: RegionTarget | None = None
        self.target_started_at = 0.0
        self.target_sample_start_index = 0
        self.samples: list[RegionSample] = []
        self.frame_index = 0

    def start_target(self, target: RegionTarget) -> None:
        with self.lock:
            self.active_target = target
            self.target_started_at = time.monotonic()
            self.target_sample_start_index = len(self.samples)

    def stop_target(self) -> int:
        with self.lock:
            was_active = self.active_target is not None
            self.active_target = None
            if not was_active:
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

            predicted_region = classify_region(
                x_pred,
                y_pred,
                self.screen_width,
                self.screen_height,
            )
            self.samples.append(
                RegionSample(
                    timestamp=time.time(),
                    target_id=target.target_id,
                    region_name=target.region_name,
                    x_target=target.x_target,
                    y_target=target.y_target,
                    x_pred=x_pred,
                    y_pred=y_pred,
                    pixel_error=math.hypot(
                        x_pred - target.x_target,
                        y_pred - target.y_target,
                    ),
                    predicted_region=predicted_region,
                    region_hit=predicted_region == target.region_name,
                )
            )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure EyesOn error and classification accuracy in four screen regions."
    )
    parser.add_argument(
        "--targets",
        default=None,
        help="Optional CSV containing four region targets",
    )
    parser.add_argument("--screen-width", default=1920, type=int)
    parser.add_argument("--screen-height", default=1080, type=int)
    parser.add_argument(
        "--calibration-file",
        default="avaliacoes/luiz/calib_file.csv",
    )
    parser.add_argument("--results-dir", default=str(DEFAULT_RESULTS_DIR))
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


def default_targets(screen_width: int, screen_height: int) -> list[RegionTarget]:
    return [
        RegionTarget("1", "top_left", screen_width * 0.25, screen_height * 0.25, 5.0, 1.0),
        RegionTarget("2", "top_right", screen_width * 0.75, screen_height * 0.25, 5.0, 1.0),
        RegionTarget("3", "bottom_left", screen_width * 0.25, screen_height * 0.75, 5.0, 1.0),
        RegionTarget("4", "bottom_right", screen_width * 0.75, screen_height * 0.75, 5.0, 1.0),
    ]


def write_targets(path: pathlib.Path, targets: list[RegionTarget]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as file_handle:
        writer = csv.writer(file_handle)
        writer.writerow(
            [
                "target_id",
                "region_name",
                "x_target",
                "y_target",
                "duration_seconds",
                "discard_seconds",
            ]
        )
        for target in targets:
            writer.writerow(
                [
                    target.target_id,
                    target.region_name,
                    f"{target.x_target:g}",
                    f"{target.y_target:g}",
                    f"{target.duration_seconds:g}",
                    f"{target.discard_seconds:g}",
                ]
            )


def load_targets(
    path: pathlib.Path,
    screen_width: int,
    screen_height: int,
) -> list[RegionTarget]:
    expected_header = [
        "target_id",
        "region_name",
        "x_target",
        "y_target",
        "duration_seconds",
        "discard_seconds",
    ]
    targets = []
    target_ids = set()
    region_names = set()

    with path.open(newline="") as file_handle:
        reader = csv.DictReader(file_handle)
        if reader.fieldnames != expected_header:
            raise ValueError(
                f"Invalid target CSV header in {path}. "
                f"Expected: {','.join(expected_header)}"
            )

        for line_number, row in enumerate(reader, start=2):
            try:
                target = RegionTarget(
                    target_id=row["target_id"].strip(),
                    region_name=row["region_name"].strip(),
                    x_target=float(row["x_target"]),
                    y_target=float(row["y_target"]),
                    duration_seconds=float(row["duration_seconds"]),
                    discard_seconds=float(row["discard_seconds"]),
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid target at {path}:{line_number}") from exc

            if not target.target_id or target.target_id in target_ids:
                raise ValueError(f"Empty or duplicate target_id at {path}:{line_number}")
            if target.region_name not in REGION_ORDER:
                raise ValueError(f"Invalid region_name at {path}:{line_number}")
            if target.region_name in region_names:
                raise ValueError(f"Duplicate region_name at {path}:{line_number}")
            if not 0 <= target.x_target < screen_width:
                raise ValueError(f"x_target outside screen at {path}:{line_number}")
            if not 0 <= target.y_target < screen_height:
                raise ValueError(f"y_target outside screen at {path}:{line_number}")
            if target.duration_seconds <= 0:
                raise ValueError(f"duration_seconds must be positive at {path}:{line_number}")
            if not 0 <= target.discard_seconds < target.duration_seconds:
                raise ValueError(
                    f"discard_seconds must be in [0, duration_seconds) at "
                    f"{path}:{line_number}"
                )
            if (
                classify_region(
                    target.x_target,
                    target.y_target,
                    screen_width,
                    screen_height,
                )
                != target.region_name
            ):
                raise ValueError(
                    f"Target center is outside region {target.region_name} "
                    f"at {path}:{line_number}"
                )

            targets.append(target)
            target_ids.add(target.target_id)
            region_names.add(target.region_name)

    if tuple(target.region_name for target in targets) != REGION_ORDER:
        raise ValueError(
            f"{path} must contain exactly one target for each region in this order: "
            f"{','.join(REGION_ORDER)}"
        )
    return targets


def classify_region(
    x_pred: float,
    y_pred: float,
    screen_width: int,
    screen_height: int,
) -> str:
    horizontal = "left" if x_pred < screen_width / 2 else "right"
    vertical = "top" if y_pred < screen_height / 2 else "bottom"
    return f"{vertical}_{horizontal}"


def metric_values(samples: list[RegionSample]) -> dict[str, float | int]:
    if not samples:
        raise ValueError("No valid gaze samples were collected; metrics cannot be computed.")

    errors = np.asarray([sample.pixel_error for sample in samples], dtype=np.float64)
    hits = np.asarray([sample.region_hit for sample in samples], dtype=np.float64)
    return {
        "number_of_samples": int(errors.size),
        "mae_pixels": float(np.mean(errors)),
        "rmse_pixels": float(np.sqrt(np.mean(np.square(errors)))),
        "median_error_pixels": float(np.median(errors)),
        "std_error_pixels": float(np.std(errors)),
        "min_error_pixels": float(np.min(errors)),
        "max_error_pixels": float(np.max(errors)),
        "p95_error_pixels": float(np.percentile(errors, 95)),
        "region_accuracy_percent": float(np.mean(hits) * 100.0),
    }


def metrics_by_region(samples: list[RegionSample]) -> list[dict[str, float | int | str]]:
    rows = []
    for region_name in REGION_ORDER:
        region_samples = [sample for sample in samples if sample.region_name == region_name]
        metrics = metric_values(region_samples)
        rows.append(
            {
                "region_name": region_name,
                "samples": metrics["number_of_samples"],
                "mae_pixels": metrics["mae_pixels"],
                "rmse_pixels": metrics["rmse_pixels"],
                "median_error_pixels": metrics["median_error_pixels"],
                "p95_error_pixels": metrics["p95_error_pixels"],
                "region_accuracy_percent": metrics["region_accuracy_percent"],
            }
        )
    return rows


def write_raw_results(path: pathlib.Path, samples: list[RegionSample]) -> None:
    with path.open("w", newline="") as file_handle:
        writer = csv.DictWriter(file_handle, fieldnames=RAW_COLUMNS)
        writer.writeheader()
        for sample in samples:
            writer.writerow(
                {
                    "timestamp": f"{sample.timestamp:.6f}",
                    "target_id": sample.target_id,
                    "region_name": sample.region_name,
                    "x_target": f"{sample.x_target:.6f}",
                    "y_target": f"{sample.y_target:.6f}",
                    "x_pred": f"{sample.x_pred:.6f}",
                    "y_pred": f"{sample.y_pred:.6f}",
                    "pixel_error": f"{sample.pixel_error:.6f}",
                    "predicted_region": sample.predicted_region,
                    "region_hit": int(sample.region_hit),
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


def write_by_region(
    path: pathlib.Path,
    rows: list[dict[str, float | int | str]],
) -> None:
    with path.open("w", newline="") as file_handle:
        writer = csv.DictWriter(file_handle, fieldnames=BY_REGION_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: value
                    if key in ("region_name", "samples")
                    else f"{float(value):.6f}"
                    for key, value in row.items()
                }
            )


def write_latex_summary(
    path: pathlib.Path,
    summary: dict[str, float | int],
) -> None:
    rows = [
        ("MAE (pixels)", summary["mae_pixels"]),
        ("RMSE (pixels)", summary["rmse_pixels"]),
        ("Median error (pixels)", summary["median_error_pixels"]),
        ("P95 error (pixels)", summary["p95_error_pixels"]),
        (r"Region accuracy (\%)", summary["region_accuracy_percent"]),
    ]
    lines = [
        r"\begin{table}[!t]",
        r"\centering",
        r"\caption{Gaze estimation error and region classification accuracy of the EyesOn system.}",
        r"\label{tab:gaze_error}",
        r"\begin{tabular}{lc}",
        r"\hline",
        r"\textbf{Metric} & \textbf{Value} \\",
        r"\hline",
    ]
    lines.extend(f"{label} & {float(value):.2f} \\\\" for label, value in rows)
    lines.extend([r"\hline", r"\end{tabular}", r"\end{table}"])
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def write_latex_by_region(
    path: pathlib.Path,
    rows: list[dict[str, float | int | str]],
) -> None:
    lines = [
        r"\begin{table}[!t]",
        r"\centering",
        r"\caption{Region-based gaze estimation performance of the EyesOn system.}",
        r"\label{tab:gaze_error_regions}",
        r"\begin{tabular}{lccc}",
        r"\hline",
        r"\textbf{Region} & \textbf{MAE} & \textbf{RMSE} & \textbf{Accuracy} \\",
        r"\hline",
    ]
    for row in rows:
        lines.append(
            f"{REGION_LABELS[str(row['region_name'])]} & "
            f"{float(row['mae_pixels']):.2f} & "
            f"{float(row['rmse_pixels']):.2f} & "
            f"{float(row['region_accuracy_percent']):.2f}\\% \\\\"
        )
    lines.extend([r"\hline", r"\end{tabular}", r"\end{table}"])
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def draw_target(screen, pygame, target: RegionTarget, radius: int) -> None:
    screen.fill((0, 0, 0))
    width, height = screen.get_size()
    pygame.draw.line(screen, (48, 48, 48), (width // 2, 0), (width // 2, height), 1)
    pygame.draw.line(screen, (48, 48, 48), (0, height // 2), (width, height // 2), 1)
    center = (int(round(target.x_target)), int(round(target.y_target)))
    pygame.draw.circle(screen, (255, 255, 255), center, radius, width=3)
    pygame.draw.circle(screen, (255, 64, 64), center, max(4, radius // 4))
    pygame.display.flip()


def wait_for_duration(duration_seconds: float, runner, pygame) -> bool:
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


def run_benchmark(
    args: argparse.Namespace,
    targets: list[RegionTarget],
) -> list[RegionSample]:
    import pygame

    from hailo_utils import HailoDetectionRunner, pick_largest_face

    calibration = load_calibration(resolve_path(args.calibration_file))
    projector = GazeProjector(calibration, args.screen_width, args.screen_height)
    gaze_pipeline = create_gaze_pipeline(args)
    state = RegionBenchmarkState(args.screen_width, args.screen_height)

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

    try:
        runner.start()
        pygame.init()
        screen = pygame.display.set_mode(
            (args.screen_width, args.screen_height),
            pygame.FULLSCREEN,
        )
        screen.fill((0, 0, 0))
        pygame.display.flip()

        if not state.prediction_ready.wait(timeout=20.0):
            if runner.error is not None:
                raise RuntimeError("Hailo pipeline failed before first prediction.") from runner.error
            raise RuntimeError(
                "Timed out waiting for the first gaze prediction. "
                "Check the camera, face detection and model paths."
            )

        for index, target in enumerate(targets, start=1):
            print(
                f"Region {index}/{len(targets)} {target.region_name} "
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
        state.stop_target()
        cleanup_errors = []
        try:
            runner.stop(timeout=10.0)
        except Exception as exc:
            cleanup_errors.append(f"Hailo/GStreamer: {exc}")

        close_pipeline = getattr(gaze_pipeline, "close", None)
        if callable(close_pipeline):
            try:
                close_pipeline()
            except Exception as exc:
                cleanup_errors.append(f"gaze pipeline: {exc}")

        try:
            cv2.destroyAllWindows()
        except Exception as exc:
            cleanup_errors.append(f"OpenCV: {exc}")

        try:
            pygame.quit()
        except Exception as exc:
            cleanup_errors.append(f"pygame: {exc}")

        if cleanup_errors:
            print(
                "Cleanup warnings: " + "; ".join(cleanup_errors),
                file=sys.stderr,
                flush=True,
            )

    with state.lock:
        return list(state.samples)


def main() -> int:
    args = parse_args()
    if args.screen_width <= 0 or args.screen_height <= 0:
        raise ValueError("Screen dimensions must be positive.")

    if args.targets:
        targets = load_targets(
            resolve_path(args.targets),
            args.screen_width,
            args.screen_height,
        )
    else:
        targets = default_targets(args.screen_width, args.screen_height)
        write_targets(DEFAULT_TARGETS_PATH, targets)
        print(f"Generated targets: {DEFAULT_TARGETS_PATH}", flush=True)

    results_dir = resolve_path(args.results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    samples = run_benchmark(args, targets)
    summary = metric_values(samples)
    by_region = metrics_by_region(samples)

    raw_path = results_dir / "gaze_error_4regions_raw.csv"
    summary_path = results_dir / "gaze_error_4regions_summary.csv"
    by_region_path = results_dir / "gaze_error_4regions_by_region.csv"
    latex_path = results_dir / "latex_table_error_4regions.tex"
    latex_by_region_path = results_dir / "latex_table_error_4regions_by_region.tex"

    write_raw_results(raw_path, samples)
    write_summary(summary_path, summary)
    write_by_region(by_region_path, by_region)
    write_latex_summary(latex_path, summary)
    write_latex_by_region(latex_by_region_path, by_region)

    print(f"Raw samples: {raw_path}", flush=True)
    print(f"Summary: {summary_path}", flush=True)
    print(f"By region: {by_region_path}", flush=True)
    print(f"LaTeX table: {latex_path}", flush=True)
    print(f"LaTeX by region: {latex_by_region_path}", flush=True)
    print(
        f"Samples={summary['number_of_samples']} "
        f"MAE={summary['mae_pixels']:.2f}px "
        f"RMSE={summary['rmse_pixels']:.2f}px "
        f"Region accuracy={summary['region_accuracy_percent']:.2f}%",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
