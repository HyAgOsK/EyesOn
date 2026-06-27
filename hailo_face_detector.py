from __future__ import annotations

import argparse
import csv
import pathlib
import threading
import time

import cv2
import dlib
import numpy as np
import pyautogui as pag
import torch

import calculadora
import interface_google
import mouse_clicks.click as click
import new_interface
import teclado
from hailo_utils import HailoDetectionRunner, HailoAppState, FaceDetection, pick_largest_face
from l2cs import Pipeline, vis
from l2cs.vis import draw_bbox, draw_gaze


def load_and_convert_csv(file_path: str) -> np.ndarray:
    data = []
    with open(file_path, newline="") as file_handle:
        reader = csv.reader(file_handle)
        for row in reader:
            data.append([float(value) for value in row])
    return np.array(data)


def validate_calibration_data(data: np.ndarray, file_path: str) -> None:
    if data.ndim != 2 or data.shape[0] < 4 or data.shape[1] < 2:
        raise ValueError(
            f"Calibration file '{file_path}' is invalid. Expected at least 4 rows with pitch/yaw values, "
            f"but got shape {data.shape}. Run calibration_4points_hailo.py again."
        )
    if not np.isfinite(data[:4, :2]).all():
        raise ValueError(
            f"Calibration file '{file_path}' contains NaN or infinite values in the first 4 points. "
            "Run calibration_4points_hailo.py again."
        )


def parse_args():
    parser = argparse.ArgumentParser(description="EyesOn demo using Hailo face detection and CPU gaze estimation")
    parser.add_argument("--input", default="rpi", help="Hailo input source: rpi, usb, or /dev/videoX")
    parser.add_argument("--hef", default=None, help="Face detection HEF path")
    parser.add_argument("--labels-json", default=None, help="Labels JSON path for the HEF")
    parser.add_argument("--face-label", default="face", help="Label name produced by the Hailo detector")
    parser.add_argument("--min-confidence", default=0.4, type=float, help="Minimum face confidence")
    parser.add_argument("--device", default="cpu", help="PyTorch device for L2CS: cpu or cuda")
    parser.add_argument("--arch", default="ResNet50", help="L2CS architecture")
    parser.add_argument("--calibration-file", default="avaliacoes/luiz/calib_file.csv")
    parser.add_argument("--tracker-width", default=1920, type=int)
    parser.add_argument("--tracker-height", default=1080, type=int)
    parser.add_argument("--shape-predictor", default="./mouse_clicks/shape_predictor_68_face_landmarks.dat")
    return parser.parse_args()


class DemoSession:
    def __init__(
        self,
        gaze_pipeline: Pipeline,
        calibration_data: np.ndarray,
        detector,
        predictor,
        tracker_width: int,
        tracker_height: int,
    ) -> None:
        self.gaze_pipeline = gaze_pipeline
        self.detector = detector
        self.predictor = predictor
        self.tracker_width = tracker_width
        self.tracker_height = tracker_height
        self.frame_count = 0
        self.aux_tempo = True
        self.tempo = 0.0
        self.ac_tracker: list[tuple[float, bool, bool, bool]] = []

        pitch_min = np.mean((calibration_data[0][0], calibration_data[2][0]))
        pitch_max = np.mean((calibration_data[1][0], calibration_data[3][0]))
        yaw_min = np.mean((calibration_data[0][1], calibration_data[1][1]))
        yaw_max = np.mean((calibration_data[2][1], calibration_data[3][1]))
        self.pitch_offset = -pitch_min
        self.yaw_offset = -yaw_min
        self.pitch_max = pitch_max
        self.yaw_max = yaw_max

    def project_gaze(self, pitch_value: float, yaw_value: float) -> tuple[float, float]:
        pitch_max_scaled = self.pitch_max + self.pitch_offset
        yaw_max_scaled = self.yaw_max + self.yaw_offset
        pos_x = ((pitch_value + self.pitch_offset) / pitch_max_scaled) * self.tracker_width
        pos_y = ((yaw_value + self.yaw_offset) / yaw_max_scaled) * self.tracker_height
        pos_x = float(np.clip(pos_x, 0, self.tracker_width))
        pos_y = float(np.clip(pos_y, 0, self.tracker_height))
        return pos_x, pos_y

def main():
    args = parse_args()
    device_name = args.device.lower()
    if device_name.startswith("cuda") and not torch.cuda.is_available():
        print("CUDA requested, but not available. Falling back to CPU.")
        device_name = "cpu"
    device = torch.device("cuda" if device_name.startswith("cuda") else "cpu")

    calibration_data = load_and_convert_csv(args.calibration_file)
    validate_calibration_data(calibration_data, args.calibration_file)

    gaze_pipeline = Pipeline(
        weights=pathlib.Path.cwd() / "models" / "L2CSNet_gaze360.pkl",
        arch=args.arch,
        device=device,
        include_detector=False,
    )

    blink_detector = dlib.get_frontal_face_detector()
    blink_predictor = dlib.shape_predictor(args.shape_predictor)
    session = DemoSession(
        gaze_pipeline=gaze_pipeline,
        calibration_data=calibration_data,
        detector=blink_detector,
        predictor=blink_predictor,
        tracker_width=args.tracker_width,
        tracker_height=args.tracker_height,
    )

    interface_thread = threading.Thread(target=new_interface.Interface, daemon=True)
    interface_thread.start()

    def frame_handler(frame_bgr: np.ndarray, faces: list[FaceDetection], state: HailoAppState) -> np.ndarray:
        frame = frame_bgr.copy()
        largest_face = pick_largest_face(faces)

        if session.aux_tempo:
            session.tempo = time.time()
            session.aux_tempo = False

        if largest_face is None:
            cv2.putText(frame, "No face", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 255), 2)
            cv2.putText(frame, f"FPS: {state.fps:.1f}", (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
            return frame

        x1, y1, x2, y2 = largest_face.bbox
        face_crop = frame[y1:y2, x1:x2]
        if face_crop.size == 0:
            return frame

        face_rgb = cv2.cvtColor(face_crop, cv2.COLOR_BGR2RGB)
        pitch, yaw = session.gaze_pipeline.predict_gaze(face_rgb)
        pitch_value = float(pitch[0])
        yaw_value = float(yaw[0])
        pos_x, pos_y = session.project_gaze(pitch_value, yaw_value)

        blinking = click.click_mouse(session.detector, session.predictor, frame)
        if blinking >= 4:
            session.frame_count += 1
            if session.frame_count == 12:
                pag.click()
                session.frame_count = 0
                session.ac_tracker.append(
                    (
                        time.time() - session.tempo,
                        teclado.keyb_thread_on,
                        calculadora.calc_thread_on,
                        interface_google.interface_google_on,
                    )
                )
                session.aux_tempo = True
        else:
            session.frame_count = 0

        vis.move_cursor(None, teclado.keyb_thread_on, calculadora.calc_thread_on, interface_google.interface_google_on, pos_x, pos_y)

        bbox = np.array([x1, y1, x2, y2], dtype=np.float32)
        frame = draw_bbox(frame, bbox)
        draw_gaze(x1, y1, x2 - x1, y2 - y1, frame, (pitch_value, yaw_value), color=(0, 0, 255))

        cv2.putText(frame, f"Faces: {len(faces)} | FPS: {state.fps:.1f}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
        cv2.putText(frame, f"Pitch: {pitch_value:.3f} | Yaw: {yaw_value:.3f}", (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
        cv2.putText(frame, f"Cursor: ({int(pos_x)}, {int(pos_y)})", (10, 100), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
        return frame

    
    runner = HailoDetectionRunner(
        input_source=args.input,
        hef_path=args.hef,
        labels_json=args.labels_json,
        face_label=args.face_label,
        min_confidence=args.min_confidence,
        frame_handler=frame_handler,
        show_fps=False,
    )
    runner.start()

    try:
        while interface_thread.is_alive():
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass

    with open("avaliacoes/luiz/ac_tracker2.csv", "w", newline="") as file_handle:
        writer = csv.writer(file_handle)
        writer.writerow(["Tempo desde ultimo", "Teclado ativo", "Calculadora ativa", "Google ativo"])
        writer.writerows(session.ac_tracker)


if __name__ == "__main__":
    main()

