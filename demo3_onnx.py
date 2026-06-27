from __future__ import annotations

import argparse
import csv
import pathlib
import time

import cv2
import numpy as np

from eyeson_vis import AbsoluteCursorController, draw_bbox, draw_gaze
from l2cs_onnx import OnnxL2CSGaze


def parse_args():
    parser = argparse.ArgumentParser(
        description="EyesOn using only OpenCV, ONNX Runtime and pyautogui; no Hailo."
    )
    parser.add_argument("--camera", default="/dev/video0")
    parser.add_argument("--gaze-onnx", default="models/l2cs_gaze360_resnet50.onnx")
    parser.add_argument("--calibration-file", default="avaliacoes/luiz/calib_file.csv")
    parser.add_argument("--onnx-threads", default=2, type=int)
    parser.add_argument("--width", default=640, type=int)
    parser.add_argument("--height", default=480, type=int)
    parser.add_argument("--frame-rate", default=15, type=int)
    parser.add_argument("--detect-every", default=3, type=int)
    parser.add_argument("--gaze-every", default=2, type=int)
    parser.add_argument("--cursor-smoothing", default=0.7, type=float)
    parser.add_argument("--cursor-update-seconds", default=0.03, type=float)
    parser.add_argument("--no-cursor", action="store_true")
    parser.add_argument("--no-preview", action="store_true")
    parser.add_argument("--mirror", action="store_true")
    parser.add_argument("--terminal-debug-every", default=0.5, type=float)
    return parser.parse_args()


def load_calibration(file_path: str) -> np.ndarray:
    rows = []
    with open(file_path, newline="") as file_handle:
        for row in csv.reader(file_handle):
            if row:
                rows.append([float(value) for value in row])
    data = np.asarray(rows, dtype=np.float32)
    if data.ndim != 2 or data.shape[0] < 4 or data.shape[1] < 2:
        raise ValueError(f"Invalid calibration file: {file_path}")
    if not np.isfinite(data[:, :2]).all():
        raise ValueError(f"Calibration contains invalid values: {file_path}")
    return data


def build_gaze_transform(calibration: np.ndarray, width: int, height: int) -> np.ndarray:
    gaze_points = calibration[:, :2].astype(np.float32)
    if calibration.shape[1] >= 4 and np.isfinite(calibration[:, 2:4]).all():
        screen_points = calibration[:, 2:4].astype(np.float32)
    else:
        screen_points = np.array(
            [[0, 0], [width, 0], [0, height], [width, height]],
            dtype=np.float32,
        )
        gaze_points = gaze_points[:4]
    transform, status = cv2.findHomography(gaze_points, screen_points, method=0)
    if transform is None or status is None or int(status.sum()) < 4:
        raise ValueError("Could not build the four-point gaze calibration transform.")
    return transform


def project_gaze(transform: np.ndarray, pitch: float, yaw: float, width: int, height: int):
    gaze = np.array([[[pitch, yaw]]], dtype=np.float32)
    point = cv2.perspectiveTransform(gaze, transform)[0, 0]
    pos_x = float(np.clip(point[0], 0, width))
    pos_y = float(np.clip(point[1], 0, height))
    return pos_x, pos_y


def classify_position(pos_x: float, pos_y: float, width: int, height: int) -> str:
    horizontal = "CENTRO"
    vertical = "CENTRO"
    if pos_x < width * 0.35:
        horizontal = "ESQUERDA"
    elif pos_x > width * 0.65:
        horizontal = "DIREITA"
    if pos_y < height * 0.35:
        vertical = "CIMA"
    elif pos_y > height * 0.65:
        vertical = "BAIXO"
    if horizontal == vertical == "CENTRO":
        return "CENTRO"
    if horizontal == "CENTRO":
        return vertical
    if vertical == "CENTRO":
        return horizontal
    return f"{vertical}-{horizontal}"


def open_camera(source: str, width: int, height: int, frame_rate: int):
    camera_source = int(source) if source.isdigit() else source
    capture = cv2.VideoCapture(camera_source, cv2.CAP_V4L2)
    capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    capture.set(cv2.CAP_PROP_FPS, frame_rate)
    capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    if not capture.isOpened():
        raise RuntimeError(f"Could not open camera: {source}")
    return capture


def largest_face(detections):
    if len(detections) == 0:
        return None
    return max(detections, key=lambda face: int(face[2]) * int(face[3]))


def main():
    args = parse_args()
    gaze_model = OnnxL2CSGaze(pathlib.Path(args.gaze_onnx), threads=args.onnx_threads)
    calibration = load_calibration(args.calibration_file)

    cursor = None
    screen_width, screen_height = 1920, 1080
    if not args.no_cursor:
        cursor = AbsoluteCursorController(
            smoothing=args.cursor_smoothing,
            min_interval=args.cursor_update_seconds,
        )
        if not cursor.available:
            raise RuntimeError(f"System cursor is unavailable: {cursor.error}")
        screen_width, screen_height = cursor.screen_width, cursor.screen_height

    transform = build_gaze_transform(calibration, screen_width, screen_height)
    capture = open_camera(args.camera, args.width, args.height, args.frame_rate)
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    face_detector = cv2.CascadeClassifier(cascade_path)
    if face_detector.empty():
        raise RuntimeError(f"Could not load OpenCV face detector: {cascade_path}")

    frame_index = 0
    last_bbox = None
    last_pitch_yaw = None
    last_mouse = None
    last_debug_time = 0.0
    fps = 0.0
    last_frame_time = time.monotonic()

    print("[onnx] execucao sem Hailo iniciada; pressione Q para sair", flush=True)
    try:
        while True:
            success, frame = capture.read()
            if not success:
                print("[onnx] falha ao capturar frame", flush=True)
                time.sleep(0.05)
                continue
            if args.mirror:
                frame = cv2.flip(frame, 1)

            now_mono = time.monotonic()
            elapsed = now_mono - last_frame_time
            last_frame_time = now_mono
            if elapsed > 0:
                instant_fps = 1.0 / elapsed
                fps = instant_fps if fps == 0 else (0.9 * fps + 0.1 * instant_fps)

            frame_index += 1
            if last_bbox is None or frame_index % max(1, args.detect_every) == 0:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                faces = face_detector.detectMultiScale(
                    gray,
                    scaleFactor=1.1,
                    minNeighbors=5,
                    minSize=(80, 80),
                )
                face = largest_face(faces)
                if face is not None:
                    x, y, width, height = [int(value) for value in face]
                    pad_x = int(width * 0.12)
                    pad_y = int(height * 0.16)
                    last_bbox = (
                        max(0, x - pad_x),
                        max(0, y - pad_y),
                        min(frame.shape[1], x + width + pad_x),
                        min(frame.shape[0], y + height + pad_y),
                    )
                else:
                    last_bbox = None

            if last_bbox is not None:
                x1, y1, x2, y2 = last_bbox
                face_crop = frame[y1:y2, x1:x2]
                if face_crop.size and (
                    last_pitch_yaw is None or frame_index % max(1, args.gaze_every) == 0
                ):
                    face_rgb = cv2.cvtColor(face_crop, cv2.COLOR_BGR2RGB)
                    pitch, yaw = gaze_model.predict_gaze(face_rgb)
                    last_pitch_yaw = float(pitch[0]), float(yaw[0])

                if last_pitch_yaw is not None:
                    pitch_value, yaw_value = last_pitch_yaw
                    pos_x, pos_y = project_gaze(
                        transform,
                        pitch_value,
                        yaw_value,
                        screen_width,
                        screen_height,
                    )
                    if cursor is not None:
                        moved = cursor.move(pos_x, pos_y, screen_width, screen_height)
                        if moved is not None:
                            last_mouse = moved

                    draw_bbox(frame, np.array(last_bbox, dtype=np.float32))
                    draw_gaze(
                        x1,
                        y1,
                        x2 - x1,
                        y2 - y1,
                        frame,
                        last_pitch_yaw,
                        color=(0, 0, 255),
                    )

                    gaze_x = int((pos_x / screen_width) * (frame.shape[1] - 1))
                    gaze_y = int((pos_y / screen_height) * (frame.shape[0] - 1))
                    cv2.drawMarker(
                        frame,
                        (gaze_x, gaze_y),
                        (0, 255, 255),
                        cv2.MARKER_CROSS,
                        26,
                        2,
                    )
                    if last_mouse is not None:
                        mouse_x = int((last_mouse[0] / screen_width) * (frame.shape[1] - 1))
                        mouse_y = int((last_mouse[1] / screen_height) * (frame.shape[0] - 1))
                        cv2.circle(frame, (mouse_x, mouse_y), 12, (255, 0, 255), 3)

                    now = time.monotonic()
                    if now - last_debug_time >= args.terminal_debug_every:
                        last_debug_time = now
                        label = classify_position(pos_x, pos_y, screen_width, screen_height)
                        print(
                            f"[onnx] olhar={label} gaze=({int(pos_x)},{int(pos_y)}) "
                            f"mouse={last_mouse} pitch={pitch_value:.3f} "
                            f"yaw={yaw_value:.3f} fps={fps:.1f}",
                            flush=True,
                        )
            else:
                cv2.putText(
                    frame,
                    "Rosto nao detectado",
                    (10, 65),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.8,
                    (0, 255, 255),
                    2,
                )

            cv2.putText(
                frame,
                f"ONNX CPU | FPS: {fps:.1f}",
                (10, 30),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8,
                (0, 255, 0),
                2,
            )
            if not args.no_preview:
                cv2.imshow("EyesOn ONNX sem Hailo", frame)
                if cv2.waitKey(1) & 0xFF in (ord("q"), ord("Q")):
                    break
    finally:
        capture.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
