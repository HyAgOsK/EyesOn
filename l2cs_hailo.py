from __future__ import annotations

import logging
from functools import partial
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np

from hailo_apps.python.core.common.hailo_inference import HailoInfer


LOGGER = logging.getLogger(__name__)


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


class HailoL2CSGaze:
    """Drop-in gaze predictor for L2CS HEF files.

    The local PyTorch Pipeline assigns the first model output to pitch and the
    second to yaw, even though the export names are yaw/pitch. This class keeps
    that behavior so calibration remains compatible when switching backends.
    """

    def __init__(self, hef_path: str | Path, input_type: str = "FLOAT32", output_type: str = "FLOAT32") -> None:
        self.infer = HailoInfer(str(hef_path), batch_size=1, input_type=input_type, output_type=output_type)
        self.input_shape = tuple(self.infer.get_input_shape())
        self.output_names = [info.name for info in self.infer.get_hef().get_output_vstream_infos()]
        if len(self.output_names) != 2:
            raise ValueError(f"L2CS HEF must expose exactly 2 outputs, got {self.output_names}")
        LOGGER.info("Loaded L2CS HEF %s with input shape %s and outputs %s", hef_path, self.input_shape, self.output_names)

    def _input_layout(self) -> tuple[int, int, str]:
        shape = self.input_shape
        if len(shape) == 3 and shape[-1] == 3:
            return int(shape[1]), int(shape[0]), "hwc"
        if len(shape) == 3 and shape[0] == 3:
            return int(shape[2]), int(shape[1]), "chw"
        if len(shape) == 4 and shape[-1] == 3:
            return int(shape[2]), int(shape[1]), "hwc"
        if len(shape) == 4 and shape[1] == 3:
            return int(shape[3]), int(shape[2]), "chw"
        raise ValueError(f"Unsupported L2CS HEF input shape: {shape}")

    def _preprocess(self, face_rgb: np.ndarray) -> np.ndarray:
        width, height, layout = self._input_layout()
        image = cv2.resize(face_rgb, (width, height), interpolation=cv2.INTER_LINEAR)
        image = image.astype(np.float32)
        if layout == "chw":
            image = np.transpose(image, (2, 0, 1))
        return image

    @staticmethod
    def _collect_outputs(completion_info, bindings_list, output_holder: list[dict[str, np.ndarray]]) -> None:
        if completion_info.exception:
            raise RuntimeError(f"Hailo L2CS inference failed: {completion_info.exception}")
        for bindings in bindings_list:
            output_holder.append(
                {
                    name: np.asarray(bindings.output(name).get_buffer())
                    for name in bindings._output_names
                }
            )

    def predict_gaze(self, face_rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        output_holder: list[dict[str, np.ndarray]] = []
        sample = self._preprocess(face_rgb)
        job = self.infer.run([sample], partial(self._collect_outputs, output_holder=output_holder))
        job.wait(10000)

        if not output_holder:
            raise RuntimeError("Hailo L2CS inference finished without outputs.")

        outputs = output_holder[0]
        ordered_outputs: Sequence[np.ndarray] = [outputs[name] for name in self.output_names]
        pitch = _logits_to_radians(ordered_outputs[0])
        yaw = _logits_to_radians(ordered_outputs[1])
        return pitch, yaw

    def close(self) -> None:
        self.infer.close()
