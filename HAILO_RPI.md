# EyesOn on Raspberry Pi + Hailo

This setup has two execution modes:

- Hailo for face detection
- ONNX Runtime/L2CS on CPU for gaze estimation when `--gaze-hef` is not provided
- PyTorch/L2CS on CPU only when forced with `--gaze-backend torch`
- Hailo for gaze estimation when a compiled L2CS HEF is passed with `--gaze-hef`
- dlib landmarks on the Hailo face ROI for blink click

The Raspberry Pi runtime can execute `.hef` files, but this Pi currently has only HailoRT (`hailo` and
`hailortcli`). It does not have the Hailo Dataflow Compiler / `hailomz`, so it cannot convert the
local `.pkl` or `.onnx` into HEF on-device. Compile the L2CS model on an x86_64 Ubuntu machine, then
copy the resulting HEF back to the Pi.

If you cannot compile HEF now, use the ONNX path below. Hailo still runs face detection; ONNX Runtime
replaces the PyTorch `.pkl` for gaze.

## Requirements

- Raspberry Pi 5
- Hailo stack already working
- `hailo-detect --input rpi --show-fps` already validated
- `hailo-apps` Python packages installed and available in the active shell
- EyesOn repository cloned on the Raspberry Pi

## Python environment

Inside `MainCode/`:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install numpy opencv-python pygame pyautogui imutils dlib torch torchvision scipy pandas pillow matplotlib
pip install git+https://github.com/elliottzheng/face-detection
```

## Face detection model

You need a Hailo HEF for face detection with built-in NMS.

Recommended options:

- RetinaFace MobileNetV1
- SCRFD

The scripts assume the face label is `"face"` by default. The Hailo face-recognition pipeline resolves
its postprocess config internally, so do not pass `--labels-json` for this pipeline.

On Hailo-8L, the default face-recognition pipeline uses `scrfd_2.5g` for face detection.

## Fastest Working Run On The Pi

Use this first. It runs face detection on Hailo, L2CS through ONNX Runtime, and dlib only on the face
ROI already found by Hailo:

```bash
cd /home/hyago/Desktop/teste_v0/EyesOn/vFinal-Artigo/MainCode
source hailo-apps-infra/venvrasphailo/bin/activate

python calibration_4points_hailo.py \
  --input rpi \
  --hef /path/to/scrfd_2.5g.hef \
  --face-label face \
  --gaze-backend onnx \
  --gaze-onnx models/l2cs_gaze360_resnet50.onnx \
  --onnx-threads 2

python demo3_hailo.py \
  --input rpi \
  --hef /path/to/scrfd_2.5g.hef \
  --face-label face \
  --gaze-backend onnx \
  --gaze-onnx models/l2cs_gaze360_resnet50.onnx \
  --onnx-threads 2 \
  --blink-mode hailo-roi \
  --blink-every 2
```

You can lower CPU more by increasing `--blink-every` to `3` or `4`, or disable blink completely with
`--blink-mode off`.

## Build L2CS HEF On x86_64

Do this on a machine with the Hailo AI Software Suite / Dataflow Compiler installed, not on the Pi.
Use the same Hailo major toolchain as your Pi runtime when possible. This Pi is using HailoRT 4.23.0.

Copy these files to the x86 machine:

```text
models/L2CSNet_gaze360.pkl
models/export_l2cs_onnx.py
models/l2c2_hailo448.alls
models/make_l2c2_calib_npy.py
models/l2cs_face_crops/   # generated in the next step, or any representative face crops
l2cs/
```

Export ONNX at 448x448 to match the current PyTorch preprocessing:

```bash
cd /path/to/MainCode/models
PYTHONPATH=.. python export_l2cs_onnx.py \
  --weights L2CSNet_gaze360.pkl \
  --output l2cs_gaze360_resnet50_448.onnx \
  --size 448
```

Create a calibration NPY from representative face crops:

```bash
python make_l2c2_calib_npy.py \
  /path/to/l2cs_face_crops \
  l2cs_calib_448.npy \
  --size 448 \
  --limit 1024 \
  --dtype float32
```

Then compile with the DFC flow for a custom ONNX. The exact CLI name can vary by Hailo suite version,
but the required stages are always:

```bash
# 1. Parse ONNX -> HAR
hailo parser onnx l2cs_gaze360_resnet50_448.onnx \
  --hw-arch hailo8l \
  --net-name l2cs_gaze360_resnet50_448 \
  --start-node-names input \
  --end-node-names yaw pitch

# 2. Quantize/optimize with calibration data and model script
hailo optimize l2cs_gaze360_resnet50_448.har \
  --hw-arch hailo8l \
  --calib-set-path l2cs_calib_448.npy \
  --model-script l2c2_hailo448.alls

# 3. Compile optimized HAR -> HEF
hailo compiler l2cs_gaze360_resnet50_448_optimized.har \
  --hw-arch hailo8l
```

If your suite exposes only `hailomz`, use the equivalent `parse -> optimize -> compile` commands from
that installed version. The important output is:

```text
l2cs_gaze360_resnet50_448.hef
```

Copy that HEF back to:

```text
/home/hyago/Desktop/teste_v0/EyesOn/vFinal-Artigo/MainCode/models/
```

## Collect L2CS Calibration Crops On The Pi

Use this to build the calibration dataset without dlib:

```bash
cd /home/hyago/Desktop/teste_v0/EyesOn/vFinal-Artigo/MainCode
source hailo-apps-infra/venvrasphailo/bin/activate

python collect_l2cs_faces_hailo.py \
  --input rpi \
  --hef /path/to/scrfd_2.5g.hef \
  --face-label face \
  --output-dir models/l2cs_face_crops \
  --count 1024
```

Move `models/l2cs_face_crops` to the x86 compile machine and use it for `make_l2c2_calib_npy.py`.

## Run With L2CS On Hailo

After `models/l2cs_gaze360_resnet50_448.hef` exists on the Pi:

```bash
cd /home/hyago/Desktop/teste_v0/EyesOn/vFinal-Artigo/MainCode
source hailo-apps-infra/venvrasphailo/bin/activate

python calibration_4points_hailo.py \
  --input rpi \
  --hef /path/to/scrfd_2.5g.hef \
  --face-label face \
  --gaze-hef models/l2cs_gaze360_resnet50_448.hef

python demo3_hailo.py \
  --input rpi \
  --hef /path/to/scrfd_2.5g.hef \
  --face-label face \
  --gaze-hef models/l2cs_gaze360_resnet50_448.hef
```

Re-run calibration after switching from CPU L2CS to Hailo L2CS, because quantization and input size can
shift pitch/yaw slightly.

## Notes

- Keep `--device cpu` unless you explicitly have working CUDA on another platform.
- Hailo is not a PyTorch device. The Hailo integration replaces the face detector, not `torch.device`.
- If your detector uses a different label than `face`, pass it with `--face-label`.
- For USB camera input, replace `--input rpi` with `--input usb` or `--input /dev/video0`.
- The ONNX currently available is 224x224. Re-run calibration when switching between PyTorch, ONNX,
  and future HEF backends.
- Without an L2CS HEF, the Hailo cannot execute the gaze ONNX directly. ONNX Runtime is the best
  no-conversion replacement for the `.pkl` on this Pi.
- The next CPU reduction would be replacing the 68-point dlib predictor with a Hailo landmark/face-mesh
  HEF or a tiny eye-state classifier HEF.
