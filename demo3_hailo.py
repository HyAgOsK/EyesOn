from __future__ import annotations

import argparse
import csv
import pathlib
import threading
import time

import cv2
import dlib
import numpy as np

import eyeson_vis as vis
import mouse_clicks.click as click
from hailo_utils import HailoDetectionRunner, HailoAppState, FaceDetection, pick_largest_face
from eyeson_vis import draw_bbox, draw_gaze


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
    if not np.isfinite(data[:, :2]).all():
        raise ValueError(
            f"Calibration file '{file_path}' contains NaN or infinite gaze values. "
            "Run calibration_4points_hailo.py again."
        )


def classify_gaze_position(pos_x: float, pos_y: float, width: int, height: int) -> str:
    left_limit = width * 0.35
    right_limit = width * 0.65
    top_limit = height * 0.35
    bottom_limit = height * 0.65

    if pos_x < left_limit:
        horizontal = "ESQUERDA"
    elif pos_x > right_limit:
        horizontal = "DIREITA"
    else:
        horizontal = "CENTRO"

    if pos_y < top_limit:
        vertical = "CIMA"
    elif pos_y > bottom_limit:
        vertical = "BAIXO"
    else:
        vertical = "CENTRO"

    if horizontal == "CENTRO" and vertical == "CENTRO":
        return "CENTRO"
    if horizontal == "CENTRO":
        return vertical
    if vertical == "CENTRO":
        return horizontal
    return f"{vertical}-{horizontal}"


def parse_args():
    parser = argparse.ArgumentParser(description="EyesOn demo using Hailo face detection and CPU gaze estimation")
    parser.add_argument("--input", default="rpi", help="Hailo input source: rpi, usb, or /dev/videoX")
    parser.add_argument("--hef", default=None, help="Face detection HEF path")
    parser.add_argument("--labels-json", default=None, help="Optional SCRFD labels/config JSON; usually not needed")
    parser.add_argument("--face-label", default="face", help="Label name produced by the Hailo detector")
    parser.add_argument("--min-confidence", default=0.4, type=float, help="Minimum face confidence")
    parser.add_argument("--device", default="cpu", help="PyTorch device for L2CS: cpu or cuda")
    parser.add_argument("--arch", default="ResNet50", help="L2CS architecture")
    parser.add_argument("--gaze-backend", default="auto", choices=("auto", "onnx", "torch", "hailo"))
    parser.add_argument("--gaze-onnx", default="models/l2cs_gaze360_resnet50.onnx")
    parser.add_argument("--onnx-threads", default=2, type=int)
    parser.add_argument("--gaze-hef", default=None, help="Optional L2CS gaze HEF path. When set, gaze runs on Hailo.")
    parser.add_argument("--calibration-file", default="avaliacoes/luiz/calib_file_5points.csv")
    parser.add_argument("--tracker-width", default=1920, type=int)
    parser.add_argument("--tracker-height", default=1080, type=int)
    parser.add_argument("--shape-predictor", default="./mouse_clicks/shape_predictor_68_face_landmarks.dat")
    parser.add_argument("--blink-mode", default="hailo-roi", choices=("hailo-roi", "dlib", "off"))
    parser.add_argument("--blink-every", default=2, type=int, help="Run blink landmark inference every N frames")
    parser.add_argument("--video-width", default=640, type=int)
    parser.add_argument("--video-height", default=480, type=int)
    parser.add_argument("--frame-rate", default=15, type=int)
    parser.add_argument("--gaze-every", default=2, type=int, help="Run ONNX/HEF gaze every N detected frames")
    parser.add_argument("--cursor-mode", default="absolute", choices=("absolute", "step", "off"))
    parser.add_argument("--cursor-smoothing", default=0.3, type=float)
    parser.add_argument("--cursor-update-seconds", default=0.5, type=float)
    parser.add_argument("--visual-cursor", dest="visual_cursor", action="store_true")
    parser.add_argument("--no-visual-cursor", dest="visual_cursor", action="store_false")
    parser.add_argument("--preview", dest="preview", action="store_true", help="Show the Hailo camera window")
    parser.add_argument("--no-preview", dest="preview", action="store_false", help="Hide the Hailo camera window")
    parser.add_argument("--show-fps", action="store_true", help="Overlay FPS in the Hailo preview")
    parser.add_argument("--terminal-debug", dest="terminal_debug", action="store_true", default=True)
    parser.add_argument("--no-terminal-debug", dest="terminal_debug", action="store_false")
    parser.add_argument("--terminal-debug-every", default=0.5, type=float)
    parser.set_defaults(preview=False, visual_cursor=True)
    return parser.parse_args()


def create_gaze_pipeline(args):
    if args.gaze_hef or args.gaze_backend == "hailo":
        if not args.gaze_hef:
            raise ValueError("--gaze-backend hailo requires --gaze-hef")
        from l2cs_hailo import HailoL2CSGaze

        print(f"Using Hailo L2CS gaze HEF: {args.gaze_hef}")
        return HailoL2CSGaze(args.gaze_hef)

    onnx_path = pathlib.Path(args.gaze_onnx)
    if args.gaze_backend in ("auto", "onnx") and onnx_path.exists():
        from l2cs_onnx import OnnxL2CSGaze

        print(f"Using ONNX Runtime L2CS gaze: {onnx_path}")
        return OnnxL2CSGaze(onnx_path, threads=args.onnx_threads)

    if args.gaze_backend == "onnx":
        raise FileNotFoundError(f"ONNX gaze model not found: {onnx_path}")

    import torch
    from l2cs import Pipeline

    device_name = args.device.lower()
    if device_name.startswith("cuda") and not torch.cuda.is_available():
        print("CUDA requested, but not available. Falling back to CPU.")
        device_name = "cpu"
    device = torch.device("cuda" if device_name.startswith("cuda") else "cpu")
    print("Using PyTorch L2CS gaze (.pkl)")
    return Pipeline(
        weights=pathlib.Path.cwd() / "models" / "L2CSNet_gaze360.pkl",
        arch=args.arch,
        device=device,
        include_detector=False,
    )


class DemoSession:
    def __init__(
        self,
        gaze_pipeline,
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
        self.blink_tick = 0
        self.gaze_tick = 0
        self.last_pitch_yaw: tuple[float, float] | None = None
        self.last_blinking = 0.0
        self.aux_tempo = True
        self.tempo = 0.0
        self.last_debug_time = 0.0
        self.last_system_cursor: tuple[int, int] | None = None
        self.ac_tracker: list[tuple[float, bool, bool, bool]] = []

        gaze_points = calibration_data[:, :2].astype(np.float32)
        if calibration_data.shape[1] >= 4 and np.isfinite(calibration_data[:, 2:4]).all():
            screen_points = calibration_data[:, 2:4].astype(np.float32)
        else:
            screen_points = np.array(
                [
                    [0, 0],
                    [tracker_width, 0],
                    [0, tracker_height],
                    [tracker_width, tracker_height],
                ],
                dtype=np.float32,
            )
            gaze_points = gaze_points[:4]

        self.gaze_to_screen, status = cv2.findHomography(gaze_points, screen_points, method=0)
        if self.gaze_to_screen is None or status is None or int(status.sum()) < 4:
            raise ValueError(
                "Could not build a 4-point gaze calibration transform. "
                "The calibration points are probably too close or invalid."
            )

    def project_gaze(self, pitch_value: float, yaw_value: float) -> tuple[float, float]:
        gaze_point = np.array([[[pitch_value, yaw_value]]], dtype=np.float32)
        screen_point = cv2.perspectiveTransform(gaze_point, self.gaze_to_screen)[0, 0]
        pos_x = float(screen_point[0])
        pos_y = float(screen_point[1])
        pos_x = float(np.clip(pos_x, 0, self.tracker_width))
        pos_y = float(np.clip(pos_y, 0, self.tracker_height))
        return pos_x, pos_y

def main():
    args = parse_args()

    import calculadora
    import interface_google
    import new_interface
    import teclado

    calibration_data = load_and_convert_csv(args.calibration_file)
    validate_calibration_data(calibration_data, args.calibration_file)

    gaze_pipeline = create_gaze_pipeline(args)

    blink_detector = dlib.get_frontal_face_detector() if args.blink_mode == "dlib" else None
    blink_predictor = dlib.shape_predictor(args.shape_predictor)
    session = DemoSession(
        gaze_pipeline=gaze_pipeline,
        calibration_data=calibration_data,
        detector=blink_detector,
        predictor=blink_predictor,
        tracker_width=args.tracker_width,
        tracker_height=args.tracker_height,
    )

    cursor_controller = None
    if args.cursor_mode == "absolute":
        cursor_controller = vis.AbsoluteCursorController(
            smoothing=args.cursor_smoothing,
            min_interval=args.cursor_update_seconds,
        )

    new_interface.set_visual_cursor_enabled(args.visual_cursor)
    interface_thread = threading.Thread(target=new_interface.Interface, daemon=True)
    interface_thread.start()

    def frame_handler(frame_bgr: np.ndarray, faces: list[FaceDetection], state: HailoAppState) -> np.ndarray:
        frame = frame_bgr.copy()
        largest_face = pick_largest_face(faces)

        if session.aux_tempo:
            session.tempo = time.time()
            session.aux_tempo = False

        if largest_face is None:
            now = time.time()
            if args.terminal_debug and now - session.last_debug_time >= args.terminal_debug_every:
                session.last_debug_time = now
                print(f"[debug] rosto=NAO_DETECTADO fps={state.fps:.1f}", flush=True)
            cv2.putText(frame, "No face", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 255), 2)
            cv2.putText(frame, f"FPS: {state.fps:.1f}", (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
            return frame

        x1, y1, x2, y2 = largest_face.bbox
        face_crop = frame[y1:y2, x1:x2]
        if face_crop.size == 0:
            return frame

        session.gaze_tick += 1
        if session.last_pitch_yaw is None or session.gaze_tick >= max(1, args.gaze_every):
            session.gaze_tick = 0
            face_rgb = cv2.cvtColor(face_crop, cv2.COLOR_BGR2RGB)
            pitch, yaw = session.gaze_pipeline.predict_gaze(face_rgb)
            session.last_pitch_yaw = (float(pitch[0]), float(yaw[0]))
        pitch_value, yaw_value = session.last_pitch_yaw
        pos_x, pos_y = session.project_gaze(pitch_value, yaw_value)

        blinking = session.last_blinking
        click_fired = False
        if args.blink_mode != "off":
            session.blink_tick += 1
            if session.blink_tick >= max(1, args.blink_every):
                session.blink_tick = 0
                if args.blink_mode == "hailo-roi":
                    blinking = click.click_mouse_bbox(session.predictor, frame, largest_face.bbox)
                else:
                    blinking = click.click_mouse(session.detector, session.predictor, frame)
                session.last_blinking = blinking
        if blinking >= 4:
            session.frame_count += 1
            if session.frame_count == 12:
                try:
                    if cursor_controller is not None and cursor_controller.available:
                        cursor_controller.pag.click()
                    else:
                        import pyautogui as pag

                        pag.click()
                    click_fired = True
                except Exception as exc:
                    print(f"[cursor] erro ao clicar: {type(exc).__name__}: {exc}", flush=True)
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

        if args.cursor_mode == "absolute" and cursor_controller is not None:
            moved_cursor = cursor_controller.move(
                pos_x,
                pos_y,
                args.tracker_width,
                args.tracker_height,
            )
            if moved_cursor is not None:
                session.last_system_cursor = moved_cursor
                new_interface.update_visual_cursor(*moved_cursor)
        elif args.cursor_mode == "step":
            vis.move_cursor(
                None,
                teclado.keyb_thread_on,
                calculadora.calc_thread_on,
                interface_google.interface_google_on,
                pos_x,
                pos_y,
            )
            try:
                import pyautogui as pag

                position = pag.position()
                session.last_system_cursor = (position.x, position.y)
                new_interface.update_visual_cursor(position.x, position.y)
            except Exception:
                pass
        elif args.visual_cursor:
            new_interface.update_visual_cursor(pos_x, pos_y)

        now = time.time()
        if args.terminal_debug and (click_fired or now - session.last_debug_time >= args.terminal_debug_every):
            session.last_debug_time = now
            gaze_label = classify_gaze_position(pos_x, pos_y, args.tracker_width, args.tracker_height)
            blink_state = "OLHO_FECHADO" if blinking >= 4 else "OLHO_ABERTO"
            click_text = " CLICK" if click_fired else ""
            mouse_position = session.last_system_cursor or ("?", "?")
            print(
                f"[debug] olhar={gaze_label} gaze=({int(pos_x)},{int(pos_y)}) "
                f"mouse=({mouse_position[0]},{mouse_position[1]}) "
                f"pitch={pitch_value:.3f} yaw={yaw_value:.3f} "
                f"blink={blinking:.2f} {blink_state} fechar_frames={session.frame_count}/12 "
                f"fps={state.fps:.1f}{click_text}",
                flush=True,
            )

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
        frame_width=args.video_width,
        frame_height=args.video_height,
        frame_handler=frame_handler,
        show_fps=args.show_fps,
        display=args.preview,
        frame_rate=args.frame_rate,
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
