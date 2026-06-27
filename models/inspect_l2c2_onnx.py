from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np
import onnx

try:
    import onnxruntime as ort
except ImportError:
    ort = None


MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect an exported L2CS ONNX model.")
    parser.add_argument("onnx_path", type=Path, help="Path to the ONNX model")
    parser.add_argument("--image", type=Path, default=None, help="Optional face crop image for test inference")
    return parser.parse_args()


def preprocess_image(image_path: Path) -> np.ndarray:
    frame = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if frame is None:
        raise FileNotFoundError(f"Failed to load image: {image_path}")

    frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    frame = cv2.resize(frame, (448, 448), interpolation=cv2.INTER_LINEAR)
    frame = frame.astype(np.float32) / 255.0
    frame = (frame - MEAN) / STD
    frame = np.transpose(frame, (2, 0, 1))
    return np.expand_dims(frame, axis=0).astype(np.float32)


def logits_to_angle(logits: np.ndarray) -> float:
    logits = logits.astype(np.float32)
    logits = logits - np.max(logits, axis=1, keepdims=True)
    probs = np.exp(logits)
    probs /= np.sum(probs, axis=1, keepdims=True)
    idx = np.arange(logits.shape[1], dtype=np.float32)
    degrees = np.sum(probs * idx[None, :], axis=1) * 4.0 - 180.0
    radians = degrees * np.pi / 180.0
    return float(radians[0])


def main() -> None:
    args = parse_args()
    model = onnx.load(str(args.onnx_path))
    onnx.checker.check_model(model)
    graph = model.graph

    print(f"Model: {args.onnx_path}")
    print("Inputs:")
    for tensor in graph.input:
        dims = [dim.dim_value or dim.dim_param or "?" for dim in tensor.type.tensor_type.shape.dim]
        print(f"  - {tensor.name}: {dims}")

    print("Outputs:")
    for tensor in graph.output:
        dims = [dim.dim_value or dim.dim_param or "?" for dim in tensor.type.tensor_type.shape.dim]
        print(f"  - {tensor.name}: {dims}")

    if ort is None:
        print("onnxruntime is not installed; skipping inference test.")
        return

    session = ort.InferenceSession(str(args.onnx_path), providers=["CPUExecutionProvider"])
    input_meta = session.get_inputs()
    output_meta = session.get_outputs()
    print("ORT input names:", [item.name for item in input_meta])
    print("ORT output names:", [item.name for item in output_meta])

    if args.image is None:
        return

    sample = preprocess_image(args.image)
    outputs = session.run(None, {input_meta[0].name: sample})
    print("Output shapes:", [tuple(output.shape) for output in outputs])

    if len(outputs) == 2 and outputs[0].ndim == 2 and outputs[0].shape[1] == 90:
        yaw_radians = logits_to_angle(outputs[0])
        pitch_radians = logits_to_angle(outputs[1])
        print(f"Estimated yaw  (rad): {yaw_radians:.6f}")
        print(f"Estimated pitch(rad): {pitch_radians:.6f}")


if __name__ == "__main__":
    main()
