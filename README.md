# FG Dynamic V6 for Windows x64

Run FG.exe with the game in borderless or windowed SDR mode on the NVIDIA GPU.
Select its window, enter a target (default 320 FPS) and press Start.
F8 toggles capture when the hotkey is available. Keep the game in front.
Stop before changing resolution. If a grab stalls on a paused game,
return to the game and resume rendering so the capture call can finish.

The driver must supply NvFBC64.dll, nvcuda.dll and nvofapi64.dll and permit
NvFBC CUDA PID capture. No CUDA toolkit or separate runtime is required to run.
A protected or unavailable session stops the app. There is no capture fallback.

## CS2 controls

Stop FG before changing settings. For a V2 comparison, clear V6 and raw mouse input,
HUD, crosshair and gun/hands. Protections work independently of mouse mode.
For other games start with everything unchecked. Settings reset on launch.

Recommended for CS2 4:3 unscoped at 320 Hz with a 1000 Hz mouse
- Select the game and set 320 FPS. Match game sensitivity (default 1.5).
- Leave Raw mouse input and Continuous camera checked.
- Keep the three selective protections on and Lock full regions off.
- Stop FG before changing options. If a setting feels delayed or causes a
  visible pull after stopping, first uncheck V6 to compare with V5.
  Clear Raw mouse input for flow-only generation.

## Interactive prediction experiment

Leave V6 interactive prediction on to try the new synthesis path. Turn it
off for the V5 renderer with the same capture and pacing. Use slow turns,
abrupt mouse stops and strafing in a practice session for comparison.
Keep Raw mouse input on for action conditioning. Using only optical flow
cannot respond to mouse input until it becomes visible in a capture.

V6 bypasses the V5 inverse camera warp. It uses measured mouse motion, local
screen position, past camera motion, flow and prediction time to condition
two separable dynamic convolution passes. They combine neighboring pixels
of the latest capture. The filters still transport image content and can
behave like resampling. There is no independent world simulation. A small
12-unit ReLU network estimates color at exposed outer borders. It cannot
recover hidden geometry, players or accurate newly visible detail.

The filter radius limits predicted motion to 16 captured pixels per axis
per output relative to the latest capture. Fast turns can fall behind or
jump. Other risks include ringing, edge smearing and distorted HUD pixels.
The extra kernels and scratch buffers cost GPU time and 16 bytes per pixel.
320 is an output target. No live latency or throughput test was performed.

Weights are compiled into FG.exe. Source/train.py regenerates weights.h
with NumPy. Only synthetic moving patterns and edge signals were used.
Held-out synthetic comparisons (RMSE, lower is better)
- Procedural signal units, filter 0.0816 vs linear interpolation 0.1610.
- Normalized edge residual, small network 0.2523 vs edge repeat 0.2944.
These are component metrics before runtime clipping and protection. They
do not compare complete frames with V5 or measure CS2 fidelity.

## Continuous camera

Raw mouse input uses Windows relative Raw Input while the game is in
front. It assumes .022 degrees per count at sensitivity 1. A mouse event can
wake presentation after just one capture. It reuses the latest captured image,
including when optical flow is stale. The output target and DXGI still limit
the number of presentations. New scenery beyond the border is unavailable.

Continuous camera uses actual mouse counts without the extra V4 velocity
forecast. Each active capture provides 128 optical flow samples for a robust
estimate of camera rotation. The GPU estimates which part of a turn is still
missing from the image. That remainder affects both incoming and generated
frames. Only the remaining scene motion is extrapolated. The source image is
never overwritten or repeatedly resampled from another generated frame.
Carried correction is capped at .105 radians per axis and total correction
at .35. Tracking resets on capture gaps over 50 ms or after 100 ms of mouse
inactivity. Uncertain tracking reduces the correction.

This is an external view adjustment. The game simulation and input stay
unchanged. Moving objects, strafing, zoom, recoil, menus and low texture
can confuse camera estimates. Edges can stretch and the view may still jump.
While tracking, real captures go through optical flow before presentation,
which can cost latency. The real counter includes these corrected captures.
With V6 and Continuous camera off, V4 presents real captures directly and can use
a bounded forecast for generated views. No native NVIDIA Reflex integration.

HUD, crosshair and gun/hands start on. The default selective mode uses CS2
regions, motion, local contrast and changes between two real frames to estimate
which pixels to keep. The crosshair core stays fixed. Lock full regions skips
classification and holds whole zones, including much of the background
(about 51% total fixed at 4:3 with all masks, right hand and radius 20).
Use full locking only if selective mode misses too much.
Crosshair radius is measured at 1080p and scales with height. Try 12 for a
small crosshair and 26 for a larger one. Gun/hands assumes right-handed
unless Left-handed view is checked. Masks are approximate. Background within
protected zones holds at game FPS. Custom layouts, animations and switches
can extend beyond them. Disable individual masks to compare.

## Timing

Fresh captures can wake the timer and take the next output slot early.
Predictions are spaced using the last source interval. Uneven source rates
can still produce uneven gaps. DXGI must
still admit each frame. Pending predictions can be dropped until submission.
CUDA waits on a per-slot capture event. The capture thread checks completion
before reusing a buffer. Grab to submit is a one-second mean in microseconds
from grab return and event recording to the start of the D3D draw routine.
It excludes capture time, pending GPU work, presentation and scanout. Zero
can indicate no samples. It does not measure input latency.

## Pipeline

Three interop buffers hold the producer, latest pending capture and display
source. The producer replaces stale pending captures. CUDA converts each
accepted frame at source resolution to an NVOFA grayscale input. After the
first pair, NVOFA produces current-to-previous 4x4 FAST vectors without cost
output. CUDA samples the current frame using those vectors at each target tick.
A long source gap resets prediction. No CPU frame transfers or explicit
full-frame memcpy. D3D11 samples shared buffers in a fullscreen draw, with
DXGI scaling to the game client area. Driver-internal transfers are unmeasured.

The counters show submitted frames, not physical refreshes or input latency.
The first pair warms up flow. Very rapid motion, newly exposed surfaces and
moving HUD edges can distort. Extrapolation does not update game simulation.

## Build

Use an x64 Visual Studio 2022 developer prompt with Windows SDK, CUDA 12.9,
Python 3 and Git. Run build.cmd. This fetches optical flow headers, compiles
embedded PTX, checks Blackwell assembly, runs CPU pacing tests and compiles
the presenter shaders. For the portable CPU kernel test use a C++20 compiler
on kernel_test.cpp. No live game or GPU benchmark is included.
