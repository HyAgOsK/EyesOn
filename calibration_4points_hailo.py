from __future__ import annotations
import argparse, csv, pathlib, threading, time
import cv2, numpy as np, pygame
from hailo_utils import HailoDetectionRunner, pick_largest_face

def calculate_positions(width=1920, height=1080, radius=50):
    return [(radius, radius), (width-radius, radius), (radius, height-radius), (width-radius, height-radius)]

def stable_window(values):
    if not values: return values
    n = len(values); a = (2*n)//5; b = (4*n)//5
    return values[a:b] if b > a else values

class Session:
    def __init__(self, w, h, radius, secs, out_csv):
        self.positions = calculate_positions(w, h, radius)
        self.point_seconds = secs
        self.output_csv = out_csv
        self.ready_event = threading.Event()
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.active_index = None
        self.pitch_samples = []
        self.yaw_samples = []
        self.results = []
        self.frame_index = 0

    def begin_point(self, idx):
        with self.lock:
            self.active_index = idx
            self.pitch_samples.clear()
            self.yaw_samples.clear()

    def add_sample(self, pitch, yaw):
        with self.lock:
            if self.active_index is None: return
            self.pitch_samples.append(pitch); self.yaw_samples.append(yaw)

    def finish_point(self):
        with self.lock:
            if self.active_index is None: return
            print(f"Point {self.active_index + 1}: samples={len(self.pitch_samples)}", flush=True)
            p = stable_window(self.pitch_samples); y = stable_window(self.yaw_samples); pos = self.positions[self.active_index]
            self.results.append((float(np.mean(p)) if p else float("nan"), float(np.mean(y)) if y else float("nan"), pos[0], pos[1]))
            self.active_index = None

    def write_output(self):
        with open(self.output_csv, "w", newline="") as f:
            csv.writer(f).writerows(self.results)

def calibration_ui(session, w, h, radius):
    pygame.init()
    screen = pygame.display.set_mode((w, h), pygame.FULLSCREEN)
    session.ready_event.wait()
    for idx, pos in enumerate(session.positions):
        session.begin_point(idx)
        screen.fill((0,0,0))
        pygame.draw.circle(screen, (255,255,255), pos, radius)
        pygame.display.flip()
        time.sleep(session.point_seconds)
        session.finish_point()
    session.write_output()
    session.stop_event.set()
    pygame.quit()

def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--input", default="usb")
    p.add_argument("--hef", "--hef-path", dest="hef", default=None)
    p.add_argument("--labels-json", default=None, help="Optional SCRFD labels/config JSON; usually not needed")
    p.add_argument("--face-label", default="face")
    p.add_argument("--min-confidence", default=0.4, type=float)
    p.add_argument("--device", default="cpu")
    p.add_argument("--arch", default="ResNet50")
    p.add_argument("--gaze-backend", default="auto", choices=("auto", "onnx", "torch", "hailo"))
    p.add_argument("--gaze-onnx", default="models/l2cs_gaze360_resnet50.onnx")
    p.add_argument("--onnx-threads", default=2, type=int)
    p.add_argument("--gaze-hef", default=None, help="Optional L2CS gaze HEF path. When set, gaze runs on Hailo.")
    p.add_argument("--video-width", default=640, type=int)
    p.add_argument("--video-height", default=480, type=int)
    p.add_argument("--frame-rate", default=15, type=int)
    p.add_argument("--gaze-every", default=2, type=int, help="Run ONNX gaze every N detected frames")
    p.add_argument("--preview", action="store_true", help="Show the Hailo camera preview window during calibration")
    p.add_argument("--show-fps", action="store_true", help="Overlay FPS in the Hailo preview")
    p.add_argument("--screen-width", default=1920, type=int)
    p.add_argument("--screen-height", default=1080, type=int)
    p.add_argument("--radius", default=50, type=int)
    p.add_argument("--point-seconds", default=5.0, type=float)
    p.add_argument("--output-csv", default="avaliacoes/luiz/calib_file.csv")
    return p.parse_args()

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

    device = torch.device("cpu" if not args.device.lower().startswith("cuda") or not torch.cuda.is_available() else "cuda")
    print("Using PyTorch L2CS gaze (.pkl)", flush=True)
    return Pipeline(weights=pathlib.Path.cwd() / "models" / "L2CSNet_gaze360.pkl", arch=args.arch, device=device, include_detector=False)

def main():
    args = parse_args()
    out = pathlib.Path(args.output_csv); out.parent.mkdir(parents=True, exist_ok=True)
    gaze = create_gaze_pipeline(args)
    session = Session(args.screen_width, args.screen_height, args.radius, args.point_seconds, str(out))

    def frame_handler(frame_bgr, faces, state):
        if not faces:
            return frame_bgr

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

    ui = threading.Thread(target=calibration_ui, args=(session, args.screen_width, args.screen_height, args.radius), daemon=True)
    ui.start()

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

    print("Calibration saved to:", out)
    print("Collected points:", session.results)

if __name__ == "__main__":
    main()
