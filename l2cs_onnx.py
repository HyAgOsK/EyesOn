from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

os.environ.setdefault("ORT_LOG_SEVERITY_LEVEL", "3")

import onnxruntime as ort

ort.set_default_logger_severity(3)

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def _softmax(logits: np.ndarray) -> np.ndarray:
    logits = logits.astype(np.float32)
    logits = logits - np.max(logits, axis=1, keepdims=True)
    probs = np.exp(logits)
    return probs / np.sum(probs, axis=1, keepdims=True)


def _logits_to_radians(logits: np.ndarray) -> np.ndarray:
    logits = np.asarray(logits, dtype=np.float32)
    if logits.ndim == 1:
        logits = logits[None, :]
    probs = _softmax(logits)
    bins = np.arange(probs.shape[1], dtype=np.float32)
    degrees = np.sum(probs * bins[None, :], axis=1) * 4.0 - 180.0
    return degrees * np.pi / 180.0


class OnnxL2CSGaze:
    """L2CS gaze predictor using ONNX Runtime instead of the PyTorch .pkl."""

    def __init__(self, onnx_path: str | Path, threads: int = 2) -> None:
        self.onnx_path = Path(onnx_path)
        if not self.onnx_path.exists():
            raise FileNotFoundError(f"ONNX model not found: {self.onnx_path}")

        options = ort.SessionOptions()
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        options.log_severity_level = 3
        if threads > 0:
            options.intra_op_num_threads = threads
            options.inter_op_num_threads = 1

        self.session = ort.InferenceSession(
            str(self.onnx_path),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.input_meta = self.session.get_inputs()[0]
        self.output_names = [output.name for output in self.session.get_outputs()]
        self.width, self.height = self._read_input_size()

    def _read_input_size(self) -> tuple[int, int]:
        shape = self.input_meta.shape
        if len(shape) == 4 and shape[1] == 3:
            return int(shape[3]), int(shape[2])
        if len(shape) == 4 and shape[-1] == 3:
            return int(shape[2]), int(shape[1])
        raise ValueError(f"Unsupported ONNX L2CS input shape: {shape}")

    def _preprocess(self, face_rgb: np.ndarray) -> np.ndarray:
        image = cv2.resize(face_rgb, (self.width, self.height), interpolation=cv2.INTER_LINEAR)
        image = image.astype(np.float32) / 255.0
        image = (image - MEAN) / STD
        image = np.transpose(image, (2, 0, 1))
        return image[None, ...].astype(np.float32)

    def predict_gaze(self, face_rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        sample = self._preprocess(face_rgb)
        outputs = self.session.run(self.output_names, {self.input_meta.name: sample})

        # Keep compatibility with the local Pipeline, which historically treats
        # the first model output as pitch and the second as yaw.
        pitch = _logits_to_radians(outputs[0])
        yaw = _logits_to_radians(outputs[1])
        return pitch, yaw
