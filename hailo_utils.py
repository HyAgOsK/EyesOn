from __future__ import annotations
import signal, sys, threading, time
from dataclasses import dataclass
from typing import Callable, Optional
import cv2, numpy as np
import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst
import hailo
from hailo_apps.python.core.common.core import get_pipeline_parser, get_resource_path, resolve_hef_path
from hailo_apps.python.core.common.buffer_utils import get_numpy_from_buffer_efficient
from hailo_apps.python.core.common.defines import (
    FACE_DETECTION_JSON_NAME,
    FACE_DETECTION_MODEL_NAME_H8,
    FACE_DETECTION_MODEL_NAME_H8L,
    FACE_DETECTION_POSTPROCESS_SO_FILENAME,
    FACE_RECOGNITION_PIPELINE,
    HAILO8L_ARCH,
    HAILO8_ARCH,
    HAILO10H_ARCH,
    RESOURCES_JSON_DIR_NAME,
    RESOURCES_SO_DIR_NAME,
    SCRFD_10G_POSTPROCESS_FUNCTION,
    SCRFD_2_5G_POSTPROCESS_FUNCTION,
)
from hailo_apps.python.core.gstreamer.gstreamer_helper_pipelines import (
    DISPLAY_PIPELINE,
    INFERENCE_PIPELINE,
    INFERENCE_PIPELINE_WRAPPER,
    QUEUE,
    TRACKER_PIPELINE,
)
from hailo_apps.python.core.gstreamer.gstreamer_app import GStreamerApp
from hailo_apps.python.core.gstreamer.gstreamer_app import app_callback_class

@dataclass
class FaceDetection:
    bbox: tuple[int, int, int, int]
    confidence: float
    label: str
    track_id: Optional[int] = None

def pick_largest_face(faces: list[FaceDetection]) -> Optional[FaceDetection]:
    return max(faces, key=lambda f: (f.bbox[2]-f.bbox[0])*(f.bbox[3]-f.bbox[1])) if faces else None

def bbox_to_pixels(bbox, width: int, height: int) -> tuple[int, int, int, int]:
    x1 = int(max(0, min(width - 1, bbox.xmin() * width)))
    y1 = int(max(0, min(height - 1, bbox.ymin() * height)))
    x2 = int(max(x1 + 1, min(width, bbox.xmax() * width)))
    y2 = int(max(y1 + 1, min(height, bbox.ymax() * height)))
    return x1, y1, x2, y2

class HailoAppState(app_callback_class):
    def __init__(self, face_label: str, min_confidence: float, frame_width: int, frame_height: int,
                 frame_handler: Optional[Callable[[np.ndarray, list[FaceDetection], "HailoAppState"], np.ndarray]] = None,
                 display: bool = True):
        super().__init__()
        self.use_frame = False
        self.display = display
        self.face_label = face_label
        self.min_confidence = min_confidence
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.frame_format = "RGB"
        self.frame_handler = frame_handler
        self.lock = threading.Lock()
        self.ready_event = threading.Event()
        self.latest_frame = None
        self.latest_faces: list[FaceDetection] = []
        self.last_fps_time = time.time()
        self.fps = 0.0

def _extract_buffer(x):
    get_buffer = getattr(x, "get_buffer", None)
    return get_buffer() if callable(get_buffer) else x

def hailo_face_recon_callback(element, buffer_or_info, user_data: HailoAppState):
    buffer = _extract_buffer(buffer_or_info)
    if buffer is None:
        return Gst.PadProbeReturn.OK

    roi = hailo.get_roi_from_buffer(buffer)
    faces: list[FaceDetection] = []
    for detection in roi.get_objects_typed(hailo.HAILO_DETECTION):
        label = detection.get_label()
        confidence = detection.get_confidence()
        if user_data.face_label not in ("", "*", "any", "auto", None) and label != user_data.face_label:
            continue
        if confidence < user_data.min_confidence:
            continue
        track_ids = detection.get_objects_typed(hailo.HAILO_UNIQUE_ID)
        track_id = track_ids[0].get_id() if track_ids else None
        faces.append(FaceDetection(
            bbox=bbox_to_pixels(detection.get_bbox(), user_data.frame_width, user_data.frame_height),
            confidence=confidence,
            label=label or "",
            track_id=track_id,
        ))

    try:
        frame = get_numpy_from_buffer_efficient(buffer, user_data.frame_format, user_data.frame_width, user_data.frame_height)
    except Exception:
        return Gst.PadProbeReturn.OK

    frame_bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)

    now = time.time()
    dt = now - user_data.last_fps_time
    user_data.last_fps_time = now
    if dt > 0:
        fps = 1.0 / dt
        user_data.fps = fps if user_data.fps == 0.0 else (0.9 * user_data.fps + 0.1 * fps)

    processed = user_data.frame_handler(frame_bgr, faces, user_data) if user_data.frame_handler else frame_bgr
    with user_data.lock:
        user_data.latest_frame = processed.copy()
        user_data.latest_faces = list(faces)
    user_data.ready_event.set()
    return Gst.PadProbeReturn.OK

class GStreamerFaceDetectionOnlyApp(GStreamerApp):
    def __init__(self, app_callback, user_data, parser=None):
        if parser is None:
            parser = get_pipeline_parser()
        parser.add_argument("--labels-json", default=None, help="Optional SCRFD labels/config JSON path")
        super().__init__(parser, user_data)

        detector_model = self.hef_path or self._default_detector_name()
        self.hef_path_detection = resolve_hef_path(
            detector_model,
            app_name=FACE_RECOGNITION_PIPELINE,
            arch=self.arch,
        )
        if self.hef_path_detection is None:
            raise RuntimeError(f"Failed to resolve SCRFD face detector HEF: {detector_model}")

        self.detection_func = self._detection_function_name()
        self.post_process_so_scrfd = get_resource_path(
            pipeline_name=None,
            resource_type=RESOURCES_SO_DIR_NAME,
            arch=self.arch,
            model=FACE_DETECTION_POSTPROCESS_SO_FILENAME,
        )
        self.labels_json = self.options_menu.labels_json or get_resource_path(
            pipeline_name=None,
            resource_type=RESOURCES_JSON_DIR_NAME,
            arch=self.arch,
            model=FACE_DETECTION_JSON_NAME,
        )
        self.app_callback = app_callback
        self.create_pipeline()

    def _default_detector_name(self) -> str:
        if self.arch == HAILO8L_ARCH:
            return FACE_DETECTION_MODEL_NAME_H8L
        return FACE_DETECTION_MODEL_NAME_H8

    def _detection_function_name(self) -> str:
        if self.arch == HAILO8L_ARCH:
            return SCRFD_2_5G_POSTPROCESS_FUNCTION
        if self.arch in (HAILO8_ARCH, HAILO10H_ARCH):
            return SCRFD_10G_POSTPROCESS_FUNCTION
        raise RuntimeError(f"Unsupported Hailo architecture for SCRFD: {self.arch}")

    def get_pipeline_string(self):
        source_pipeline = self.get_source_pipeline()
        video_sink = self.video_sink if self.user_data.display else "fakesink"
        latest_frame_queue = QUEUE(name="latest_frame_q", max_size_buffers=1, leaky="downstream")
        latest_inference_queue = QUEUE(name="latest_inference_q", max_size_buffers=1, leaky="downstream")
        callback_pipeline = (
            f"{QUEUE(name='identity_callback_q', max_size_buffers=1, leaky='downstream')} ! "
            "identity name=identity_callback "
        )
        latest_display_queue = QUEUE(name="latest_display_q", max_size_buffers=1, leaky="downstream")
        detection_pipeline = INFERENCE_PIPELINE(
            hef_path=self.hef_path_detection,
            post_process_so=self.post_process_so_scrfd,
            post_function_name=self.detection_func,
            batch_size=self.batch_size,
            config_json=self.labels_json,
        )
        return (
            f"{source_pipeline} ! "
            f"{latest_frame_queue} ! "
            f"{INFERENCE_PIPELINE_WRAPPER(detection_pipeline, bypass_max_size_buffers=1)} ! "
            f"{latest_inference_queue} ! "
            f"{TRACKER_PIPELINE(class_id=-1, kalman_dist_thr=0.7, iou_thr=0.8, init_iou_thr=0.9, keep_new_frames=1, keep_tracked_frames=2, keep_lost_frames=1, keep_past_metadata=True, name='hailo_face_tracker')} ! "
            f"{callback_pipeline} ! "
            f"{latest_display_queue} ! "
            f"{DISPLAY_PIPELINE(video_sink=video_sink, sync=self.sync, show_fps=self.show_fps)}"
        )

class HailoDetectionRunner:
    def __init__(self, input_source: str, hef_path: Optional[str], labels_json: Optional[str],
                 face_label: str, min_confidence: float, frame_width: int, frame_height: int,
                 frame_handler=None, show_fps: bool = False, display: bool = True,
                 frame_rate: Optional[int] = 15):
        self.input_source = input_source
        self.hef_path = hef_path
        self.labels_json = labels_json
        self.show_fps = show_fps
        self.frame_rate = frame_rate
        self.state = HailoAppState(face_label, min_confidence, frame_width, frame_height, frame_handler, display=display)
        self.thread = None
        self.app = None
        self.error = None
        self._stopping = threading.Event()

    def _build_argv(self):
        argv = [sys.argv[0], "--input", self.input_source, "--width", str(self.state.frame_width), "--height", str(self.state.frame_height)]
        if self.hef_path:
            argv.extend(["--hef-path", self.hef_path])
        if self.labels_json:
            argv.extend(["--labels-json", self.labels_json])
        if self.frame_rate:
            argv.extend(["--frame-rate", str(self.frame_rate)])
        if self.show_fps:
            argv.append("--show-fps")
        return argv

    def _run(self):
        prev_argv = sys.argv[:]
        orig_signal = signal.signal
        def safe_signal(sig, handler):
            try:
                return orig_signal(sig, handler)
            except ValueError:
                return None
        try:
            sys.argv = self._build_argv()
            signal.signal = safe_signal
            app = GStreamerFaceDetectionOnlyApp(hailo_face_recon_callback, self.state)
            self.app = app
            if self._stopping.is_set():
                app.shutdown()
            app.run()
        except SystemExit as exc:
            if not self._stopping.is_set() and exc.code not in (None, 0):
                self.error = exc
                raise
        except BaseException as exc:
            self.error = exc
            raise
        finally:
            self.app = None
            signal.signal = orig_signal
            sys.argv = prev_argv

    def start(self):
        self._stopping.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self, timeout: float = 5.0):
        self._stopping.set()
        app = self.app
        if app is not None:
            try:
                app.shutdown()
            except Exception as exc:
                if self.error is None:
                    self.error = exc

        thread = self.thread
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=timeout)
