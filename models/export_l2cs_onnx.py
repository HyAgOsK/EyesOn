from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path

import torch
import torchvision


def load_l2cs_class():
    model_path = Path(__file__).resolve().parents[1] / "l2cs" / "model.py"
    spec = importlib.util.spec_from_file_location("eyeson_l2cs_model", model_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to load L2CS model definition from {model_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.L2CS


def get_arch(arch: str, bins: int):
    l2cs = load_l2cs_class()
    if arch == "ResNet18":
        return l2cs(torchvision.models.resnet.BasicBlock, [2, 2, 2, 2], bins)
    if arch == "ResNet34":
        return l2cs(torchvision.models.resnet.BasicBlock, [3, 4, 6, 3], bins)
    if arch == "ResNet101":
        return l2cs(torchvision.models.resnet.Bottleneck, [3, 4, 23, 3], bins)
    if arch == "ResNet152":
        return l2cs(torchvision.models.resnet.Bottleneck, [3, 8, 36, 3], bins)
    if arch != "ResNet50":
        print("Invalid architecture; using ResNet50.")
    return l2cs(torchvision.models.resnet.Bottleneck, [3, 4, 6, 3], bins)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export the local L2CS gaze model to ONNX for Hailo compilation.")
    parser.add_argument("--weights", type=Path, default=Path("L2CSNet_gaze360.pkl"))
    parser.add_argument("--output", type=Path, default=Path("l2cs_gaze360_resnet50_448.onnx"))
    parser.add_argument("--arch", default="ResNet50")
    parser.add_argument("--size", type=int, default=448, help="Input size. Use 448 to match l2cs.utils transformations.")
    parser.add_argument("--opset", type=int, default=13)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    device = torch.device("cpu")
    model = get_arch(args.arch, 90)
    state = torch.load(args.weights, map_location=device)
    model.load_state_dict(state)
    model.eval()

    dummy = torch.randn(1, 3, args.size, args.size)
    torch.onnx.export(
        model,
        dummy,
        str(args.output),
        input_names=["input"],
        output_names=["yaw", "pitch"],
        opset_version=args.opset,
        do_constant_folding=True,
    )
    print(f"Exported {args.output} with input 1x3x{args.size}x{args.size}")


if __name__ == "__main__":
    main()
