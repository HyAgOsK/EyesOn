# EyesOn-SK

EyesOn-SK is an eye-gaze interaction system designed for Raspberry Pi with
Hailo-8L acceleration. The project combines gaze estimation, screen calibration,
cursor control, blink-based clicking, and region-based evaluation for assistive
human-computer interaction.

The system uses Hailo for real-time face detection and ONNX Runtime for L2CS
gaze estimation. This design reduces the CPU load compared with the original
CPU-heavy pipeline while preserving the interaction flow of the EyesOn system.

## Technical Basis

EyesOn-SK is based on the EyesOn eye-gaze interaction concept and uses the
following components as technical references:

- **L2CS-Net / Gaze360** for pitch and yaw gaze estimation.
- **SCRFD face detection** executed on Hailo-8L.
- **Four-point screen calibration** to map gaze angles to screen coordinates.
- **Block-based interaction**, where gaze is interpreted as navigation over
  interface regions rather than as a high-precision free cursor.
- **Blink detection** for click activation.

The evaluation protocol therefore includes both pixel error and region
classification accuracy, with emphasis on the four-region benchmark because it
matches the block-based interaction model.

## Main Files

Core applications:

- `demo3_hailo.py`: main EyesOn demo using Hailo face detection.
- `demo3_onnx.py`: ONNX-only fallback without Hailo.
- `calibration_4points_hailo.py`: four-point calibration using Hailo face detection.
- `calibration_5points_hailo.py`: optional five-point calibration experiment.

Inference and Hailo integration:

- `hailo_utils.py`: Hailo/GStreamer face detection runner.
- `hailo_face_detector.py`: standalone Hailo face detection utility.
- `l2cs_onnx.py`: ONNX Runtime wrapper for L2CS gaze estimation.
- `l2cs_hailo.py`: experimental wrapper for Hailo-based gaze estimation if an
  L2CS HEF is available.
- `eyeson_vis.py`: visualization and cursor utilities.

Evaluation:

- `benchmarks/measure_gaze_error.py`: pixel-level gaze error benchmark.
- `benchmarks/measure_gaze_error_4regions.py`: four-region benchmark for the
  block-based interface.
- `benchmarks/targets_4points.csv`: four target centers for pixel error testing.
- `benchmarks/targets_4regions.csv`: four 2x2 regions for region evaluation.

Models and calibration:

- `models/l2cs_gaze360_resnet50.onnx`
- `models/l2cs_gaze360_resnet50.onnx.data`
- `models/L2CSNet_gaze360.pkl`
- `mouse_clicks/shape_predictor_68_face_landmarks.dat`
- `avaliacoes/luiz/calib_file.csv`

## Hardware Requirements

Recommended target platform:

- Raspberry Pi
- Hailo-8L accelerator
- USB camera or Raspberry Pi camera
- Display running a graphical desktop session
- HailoRT and Hailo Python/GStreamer dependencies installed

The default tested screen resolution is `1920x1080`.

## Python Environment

Create and activate a virtual environment outside the repository, then install
the common Python dependencies:

```bash
pip install numpy opencv-python pygame onnxruntime pyautogui dlib
```

Optional PyTorch fallback:

```bash
pip install torch torchvision
```

Hailo packages are normally provided by the Hailo installation and are not
installed through `pip`.

## Model Files

The ONNX gaze model is expected at:

```text
models/l2cs_gaze360_resnet50.onnx
models/l2cs_gaze360_resnet50.onnx.data
```

The PyTorch fallback model is expected at:

```text
models/L2CSNet_gaze360.pkl
```

The blink-click landmark model is expected at:

```text
mouse_clicks/shape_predictor_68_face_landmarks.dat
```

The Hailo face detector can usually be resolved from installed Hailo resources:

```bash
--hef scrfd_2.5g
```

If automatic resolution fails, pass the full `.hef` path:

```bash
--hef /path/to/scrfd_2.5g.hef
```

## Calibration

Run the four-point calibration before using the demo or benchmarks:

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

For Raspberry Pi camera input:

```bash
--input rpi
```

The calibration file stores pitch/yaw samples and the corresponding screen
coordinates. The demo then builds a homography to project gaze estimates onto
the screen.

## Running the Hailo + ONNX Demo

This command runs face detection on Hailo and gaze estimation with ONNX Runtime:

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

- `--preview`: show the camera preview.
- `--no-preview`: hide the camera preview.
- `--cursor-mode absolute`: move the system cursor using calibrated gaze.
- `--cursor-mode off`: keep gaze debug output without moving the cursor.
- `--blink-mode hailo-roi`: use the Hailo face region for blink-click detection.
- `--blink-mode off`: disable blink clicking.
- `--terminal-debug`: print gaze direction, cursor position, blink state, and FPS.

## Running Without Hailo

The ONNX-only demo uses OpenCV face detection and ONNX Runtime gaze estimation:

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

This mode is useful for debugging the gaze model and calibration without the
Hailo pipeline.

## Four-Region Evaluation

The main evaluation mode measures whether the predicted gaze falls inside the
correct screen region. This is more representative of the EyesOn interface,
because interaction is based on blocks/regions instead of exact pixel pointing.

The screen is divided into four regions:

- top-left
- top-right
- bottom-left
- bottom-right

Run:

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

The benchmark computes:

- pixel error from the target region center;
- MAE in pixels;
- RMSE in pixels;
- median error;
- standard deviation;
- minimum and maximum error;
- P95 error;
- region classification accuracy.

Generated outputs:

```text
benchmarks/results/gaze_error_4regions_raw.csv
benchmarks/results/gaze_error_4regions_summary.csv
benchmarks/results/gaze_error_4regions_by_region.csv
benchmarks/results/latex_table_error_4regions.tex
benchmarks/results/latex_table_error_4regions_by_region.tex
```

Existing files under `benchmarks/results/` are example outputs from a real local
run and should be regenerated for each new hardware setup, calibration, or user
position.

## Pixel-Level Evaluation

A pixel-level benchmark is also available for comparison:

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

For the EyesOn block-based interface, the four-region benchmark is the preferred
metric for reporting interaction performance.

## Notes for Reproducibility

- Recalibrate whenever the camera, user distance, display resolution, or
  lighting changes.
- Keep the face centered and stable during calibration.
- Use the same screen resolution during calibration, demo execution, and
  benchmarking.
- ONNX Runtime warnings about `/sys/class/drm/card*` on Raspberry Pi are usually
  harmless if inference continues.
- If the Raspberry Pi camera raises a `FrameDurationLimits` error, use a USB
  camera or adjust the Picamera2 controls for the specific camera.

## Repository Size

The repository includes model files required by the current scripts. Some are
close to the GitHub single-file size limit:

- `models/L2CSNet_gaze360.pkl`
- `models/l2cs_gaze360_resnet50.onnx.data`
- `mouse_clicks/shape_predictor_68_face_landmarks.dat`

If GitHub rejects these files, use Git LFS:

```bash
git lfs install
git lfs track "*.pkl"
git lfs track "*.onnx.data"
git lfs track "*.dat"
git add .gitattributes
```

## Suggested Citation Context

When describing the system, use wording similar to:

> EyesOn-SK is based on the EyesOn gaze interaction approach and uses L2CS-Net
> for gaze estimation, SCRFD on Hailo-8L for face detection acceleration, and a
> four-point homography calibration to map gaze angles to screen coordinates.
> Since the interface operates over regions, system performance is reported
> using both pixel error and four-region classification accuracy.
