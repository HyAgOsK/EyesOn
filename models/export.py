import pathlib
import torch

from l2cs.utils import getArch

weights = pathlib.Path("L2CSNet_gaze360.pkl")
device = torch.device("cpu")

model = getArch("ResNet50", 90)
state = torch.load(weights, map_location=device)
model.load_state_dict(state)
model.eval()

dummy = torch.randn(1, 3, 224, 224)

torch.onnx.export(
    model,
    dummy,
    "l2cs_gaze360_resnet50.onnx",
    input_names=["input"],
    output_names=["yaw", "pitch"],
    opset_version=13,
    do_constant_folding=True,
)
