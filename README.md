# FG League V4 for Windows x64

Run FG.exe with the game in borderless or windowed SDR mode on the NVIDIA GPU.
Select its window, enter a target (default 320 FPS) and press Start.
F8 toggles capture when the hotkey is available. Keep the game in front.
Stop before changing resolution. If a grab stalls on a paused game,
return to the game and resume rendering so the capture call can finish.

The driver must supply NvFBC64.dll, nvcuda.dll and nvofapi64.dll and permit
NvFBC CUDA PID capture. No CUDA toolkit or separate runtime is required to run.
A protected or unavailable session stops the app. There is no capture fallback.

## V3 timing

Fresh captures bypass the prediction timer. Real FPS above target can exceed the target.
Use the League match window, not the launcher. Try 120 or 160 game FPS at 320 target.
Predictions stop after 1.5 source intervals or 50 ms, whichever comes first.
The CUDA buffer remap uses a separate stream with an event before reuse.
Cursor handling is unchanged. No mouse input is synthesized.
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

## V4 experimental learned filter

V4 keeps the V3 capture and pacing path. Once per accepted frame pair a CUDA
kernel refines the NVOFA grid before the existing warp. It reads four neighbors
and uses bounded least-squares gains only for small disagreements. Border,
zero, exact neighbor matches and uniform neighborhoods pass through unchanged.
The 64-entry table has four active bins. The remaining bins disable corrections.
No Surge code or weights are included. This adds GPU work and may soften motion
or increase latency. Compare with V3 at the same game FPS and output target.
Run python train.py with NumPy to reproduce weights.h and synthetic endpoint
errors in pixels (seed, raw, corrected). These simulated motion fields are
not measurements of NVOFA, gameplay, image quality or latency.
