# EyesOn-SK

EyesOn-SK is an experimental Raspberry Pi + Hailo-8L version of the EyesOn
eye-gaze interaction system. This copy contains the code used to run the
project with Hailo face detection, ONNX Runtime gaze estimation, optional
PyTorch fallback, blink-based clicking, cursor visualization, and article-ready
benchmark scripts.

The main goal of this version is to reduce CPU pressure on the Raspberry Pi by
moving face detection to Hailo and by replacing the original PyTorch `.pkl`
gaze path with an ONNX Runtime path whenever possible.

## What Was Added

- Hailo SCRFD face detection integration through `hailo_utils.py`.
- Hailo-based calibration scripts:
  - `calibration_4points_hailo.py`
  - `calibration_5points_hailo.py`
- Hailo demo application:
  - `demo3_hailo.py`
- ONNX-only fallback demo:
  - `demo3_onnx.py`
- ONNX L2CS gaze wrapper:
  - `l2cs_onnx.py`
- Optional Hailo L2CS gaze wrapper:
  - `l2cs_hailo.py`
- Benchmark scripts for paper evaluation:
  - `benchmarks/measure_gaze_error.py`
  - `benchmarks/measure_gaze_error_4regions.py`
- Four-region benchmark protocol:
  - `benchmarks/targets_4regions.csv`
- Four-point pixel benchmark protocol:
  - `benchmarks/targets_4points.csv`
- IEEE-ready LaTeX tables generated under `benchmarks/results/`.

## Repository Notes

This folder was created as a clean GitHub-ready snapshot. It excludes virtual
environments, Python caches, logs, large datasets, and the upstream
`hailo-apps-infra` clone.

The following model/data files are intentionally kept because the current
scripts depend on them:

- `models/L2CSNet_gaze360.pkl`
- `models/l2cs_gaze360_resnet50.onnx`
- `models/l2cs_gaze360_resnet50.onnx.data`
- `mouse_clicks/shape_predictor_68_face_landmarks.dat`

These files are close to the GitHub single-file limit. If GitHub rejects them,
use Git LFS or keep them outside the repository and document where to place
them locally.

## Hardware and Runtime Requirements

Tested target:

- Raspberry Pi
- Hailo-8L installed and working
- USB camera or Raspberry Pi camera
- HailoRT and Hailo Apps Python infrastructure available on the system
- Python virtual environment created outside this repository

Useful Python packages:

```bash
pip install numpy opencv-python pygame onnxruntime pyautogui dlib
```

Optional PyTorch fallback:

```bash
pip install torch torchvision
```

The Hailo Python packages are usually provided by the Hailo installation, not by
`pip`.

## Models

The default face detector is resolved from the Hailo resources by name:

```bash
--hef scrfd_2.5g
```

If your Hailo installation cannot resolve it automatically, pass the full HEF
path:

```bash
--hef /path/to/scrfd_2.5g.hef
```

The default ONNX gaze model is:

```bash
models/l2cs_gaze360_resnet50.onnx
```

Keep the external data file next to it:

```bash
models/l2cs_gaze360_resnet50.onnx.data
```

## 1. Four-Point Hailo Calibration

Run this first to generate the calibration file used by the demos and
benchmarks:

```bash
python calibration_4points_hailo.py \
  --input usb \
  --hef scrfd_2.5g \
  --face-label face \
  --gaze-backend onnx \
  --gaze-onnx models/l2cs_gaze360_resnet50.onnx \
  --onnx-threads 2 \
  --frame-rate 15 \
  --gaze-every 2 \
  --point-seconds 8 \
  --output-csv avaliacoes/luiz/calib_file.csv
```

For Raspberry Pi camera input, replace `--input usb` with:

```bash
--input rpi
```

If the Pi camera produces a `FrameDurationLimits` error, use `--input usb` with
a USB camera or adjust the Picamera2 controls for your camera.

## 2. Hailo + ONNX Demo

This runs face detection on Hailo and gaze estimation with ONNX Runtime:

```bash
python demo3_hailo.py \
  --input usb \
  --hef scrfd_2.5g \
  --gaze-backend onnx \
  --gaze-onnx models/l2cs_gaze360_resnet50.onnx \
  --calibration-file avaliacoes/luiz/calib_file.csv \
  --onnx-threads 2 \
  --frame-rate 15 \
  --gaze-every 2 \
  --cursor-mode absolute \
  --cursor-smoothing 0.7 \
  --visual-cursor \
  --terminal-debug
```

Useful options:

- `--preview`: show the Hailo camera preview.
- `--no-preview`: hide the camera preview.
- `--cursor-mode absolute`: move the system cursor using calibrated gaze.
- `--cursor-mode off`: debug gaze without moving the cursor.
- `--blink-mode hailo-roi`: blink click using the Hailo face ROI.
- `--blink-mode off`: disable blink clicking.

## 3. ONNX-Only Demo Without Hailo

Use this if you want to debug without the Hailo pipeline:

```bash
python demo3_onnx.py \
  --camera /dev/video0 \
  --gaze-onnx models/l2cs_gaze360_resnet50.onnx \
  --calibration-file avaliacoes/luiz/calib_file.csv \
  --onnx-threads 2 \
  --width 640 \
  --height 480 \
  --frame-rate 15 \
  --detect-every 3 \
  --gaze-every 2 \
  --cursor-smoothing 0.7
```

## 4. Article-Compatible Four-Region Benchmark

The paper interface is region/block based, not a high-precision free cursor.
For that reason, the most appropriate benchmark is:

```bash
python benchmarks/measure_gaze_error_4regions.py \
  --screen-width 1920 \
  --screen-height 1080 \
  --input usb \
  --hef scrfd_2.5g \
  --gaze-backend onnx \
  --gaze-onnx models/l2cs_gaze360_resnet50.onnx \
  --onnx-threads 2 \
  --frame-rate 15 \
  --gaze-every 2
```

This evaluates four 2x2 regions:

- top-left
- top-right
- bottom-left
- bottom-right

Each sample is saved with:

- target center
- predicted gaze coordinate
- pixel error from the region center
- predicted region
- region hit or miss

Generated files:

- `benchmarks/results/gaze_error_4regions_raw.csv`
- `benchmarks/results/gaze_error_4regions_summary.csv`
- `benchmarks/results/gaze_error_4regions_by_region.csv`
- `benchmarks/results/latex_table_error_4regions.tex`
- `benchmarks/results/latex_table_error_4regions_by_region.tex`

The current measured run in this snapshot reported:

- Samples: 68
- MAE: 356.46 pixels
- RMSE: 383.28 pixels
- Region accuracy: 89.71%

These are real measurement outputs from the local setup and should be rerun if
the camera, calibration, user position, screen, or model configuration changes.

## 5. Pixel Error Benchmark

The original pixel-level benchmark is still available:

```bash
python benchmarks/measure_gaze_error.py \
  --targets benchmarks/targets_4points.csv \
  --screen-width 1920 \
  --screen-height 1080 \
  --input usb \
  --hef scrfd_2.5g \
  --gaze-backend onnx \
  --gaze-onnx models/l2cs_gaze360_resnet50.onnx \
  --onnx-threads 2 \
  --frame-rate 15 \
  --gaze-every 2 \
  --run-name 4points
```

Use the four-region benchmark above for the paper if the claim is about
block-based navigation.

## Output Files

Calibration output:

```text
avaliacoes/luiz/calib_file.csv
```

Benchmark outputs:

```text
benchmarks/results/
```

The benchmark scripts do not invent results. They only write CSV and LaTeX
files after a real run.

## Troubleshooting

ONNX Runtime warnings about `/sys/class/drm/card*` on Raspberry Pi are usually
harmless if inference continues.

If Hailo cannot find the face detector, use the full HEF path instead of
`scrfd_2.5g`.

If the cursor does not move, confirm that:

- the desktop session allows `pyautogui`;
- `--cursor-mode absolute` is enabled;
- the calibration file matches the current screen resolution;
- the script is running in the same graphical session where the cursor should
move.

If benchmark shutdown prints Hailo/GStreamer messages, check whether another
process is still using the camera:

```bash
fuser /dev/video0
```

## GitHub Upload

From this folder:

```bash
cd /home/hyago/Desktop/EyesOn-sk
git init
git add .
git status
git commit -m "Add Hailo ONNX EyesOn experiments and benchmarks"
git branch -M main
git remote add origin https://github.com/YOUR_USER/YOUR_REPOSITORY.git
git push -u origin main
```

If GitHub rejects large model files, install Git LFS and track them:

```bash
git lfs install
git lfs track "*.pkl"
git lfs track "*.onnx.data"
git lfs track "*.dat"
git add .gitattributes
git add .
git commit -m "Track model files with Git LFS"
git push -u origin main
```
