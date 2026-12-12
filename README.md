# FG Dynamic V4 for Windows x64

Run FG.exe with the game in borderless or windowed SDR mode on the NVIDIA GPU.
Select its window, enter a target (default 320 FPS) and press Start.
F8 toggles capture when the hotkey is available. Keep the game in front.
Stop before changing resolution. If a grab stalls on a paused game,
return to the game and resume rendering so the capture call can finish.

The driver must supply NvFBC64.dll, nvcuda.dll and nvofapi64.dll and permit
NvFBC CUDA PID capture. No CUDA toolkit or separate runtime is required to run.
A protected or unavailable session stops the app. There is no capture fallback.

## CS2 controls

Stop FG before changing settings. For a V2 comparison, clear mouse prediction,
HUD, crosshair and gun/hands. Protections work independently of mouse mode.
For other games start with everything unchecked. Settings reset on launch.

Direct mouse rotation starts ON. Clear the checkbox for flow-only extrapolation.
Once the first capture exists, mouse input wakes the presenter independently.
With no flow pair or during a capture gap the latest raw image is sampled
directly with perspective rotation. The output still follows the target
budget and DXGI availability. Inputs may be coalesced. Optical flow stops
when stale. A capture that arrives during a mouse draw no longer cancels it.
Without temporal data, selective masks rely on edges and estimated regions.
Real frames re-anchor rotation at grab time, which may cause a visible jump
if their input is older. Unseen edges clamp to the image border. This only
changes the displayed view, never the game camera, simulation or aim.

 Match sensitivity to CS2 (default 1.5).
This experimental mode reads relative Windows Raw Input while the game is
foreground. It uses the device polling rate and does not change game input.
It estimates unscoped 4:3 camera rotation with .022 degrees/count at sens 1.
Mouse motion since capture adjusts generated frames only. Previous motion
aligned with optical flow is discounted to reduce double movement. Correction
is limited to .35 radians per axis. With valid flow, movement gets up to 3 ms of
estimated lead (35% max) based on DWM refresh timing, falling back to half
a target tick capped at 3 ms. Use a single fixed-refresh monitor and set the
target to its Hz. DWM timing is an estimate. This does not lock to scanout.
Zoom, custom yaw/pitch, menu movement and fast turns can cause drift or
snap-back. Real frames are untouched. This does not implement NVIDIA Reflex.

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
