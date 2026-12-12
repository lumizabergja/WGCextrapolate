# FG Dynamic V7 | Windows x64

Extract and run FG.exe. Use a foreground borderless or windowed SDR game on
the NVIDIA GPU. Select its window. F8 starts or stops if the hotkey is free.
Stop before changing settings or resolution. Options reset on launch.

## One-image experiment

1. Use a practice scene. Choose a view with visible detail, then stop moving.
2. Select 320 FPS, turn on Raw mouse input and use your CS2 sensitivity (1.5).
3. Check Single capture test. Start, wait for the first image and move slowly.
4. Expect 0 updates/s, increasing image age and continued output submissions.
   F8 stops the experiment. Turn off Single capture test for live play.

This test makes one NvFBC grab. It does not start a capture worker or create
an optical flow session. Only the displayed view changes. It cannot show new
game events, unseen parts of the map or actual player movement. The game
still receives your controls. After turning, the prediction can diverge
substantially from the game. Restart to take another image.

## Live mode (default)

After one initial capture, the presenter schedules only generated output at
the requested rate. Every tick samples mouse counts and predicts from the
previous generated image unless a completed correction is available. The
first and corrected outputs can look identical to their source if no motion
is predicted. A still image can produce repeated identical outputs.

A separate worker captures and estimates 4x4 FAST optical flow, then publishes
the latest completed update. Color stays in shared GPU buffers. Vector,
grayscale and tracking snapshots use GPU-local copies. The display loop uses
a separate CUDA stream. It never requests another grab or waits on the
worker's optical flow event. Shared GPU load, display availability, CUDA
interop and driver stalls can still delay output. Worker errors stop live mode.
If Stop hangs during a paused live capture, resume the game to release the grab.

Motion predicted from the last pair of captures expires after 1.5 intervals
or 50 ms, whichever comes first. Mouse input continues independently. The
camera tracker estimates input already reflected in live captures. Uncheck
Track camera during live updates to disable this correction.

## Interpreting the counters

Updates/s counts completed corrections accepted by the presenter after the
seed. Output FPS counts submissions, including any duplicates. Image age
is the time since the active image was grabbed, sampled once a second.
None of these measure physical refreshes or input-to-photon latency.

## Quality and limits

Uses the V6 synthetic-trained motion response, two conditional convolution
passes and a small neural outer-edge estimator. Weights are embedded.
Training is reproducible with Python and NumPy using Source/train.py.
The radius is 16 captured pixels per axis per prediction. Repeated filtering
can blur detail and stretch borders. Fast turns can saturate. A fresh update
can cause snapping. This is external image prediction, not a game simulation.
No native Reflex integration. No 320 FPS or one-refresh latency guarantee.

Defaults assume unscoped CS2 4:3 with .022 degrees/count at sensitivity 1.
HUD, gun/hands and crosshair protection are approximate. Radius scales from
1080p. Lock full regions also holds broad areas of background still. The
single capture test has no temporal mask data, so more background may stick.

## Requirements and build

Windows x64 with NVIDIA drivers providing CUDA and NvFBC PID access. Live
updates also need nvofapi64.dll. No capture fallback. Protected content or
unsupported capture sessions stop the app. For a rebuild use Source/build.cmd
in a Visual Studio x64 developer prompt with CUDA 12.9, Windows SDK, Python
and Git. The build fetches optical flow headers. The Windows build checks
PTX assembly for sm_120, CPU math and scheduling tests, and shader compilation.
