# FG League V5 Global | Windows x64

Extract the ZIP and run FG.exe. Select the League match window in borderless
SDR mode on your NVIDIA GPU. Start with 160 game FPS and 320 target. Press
F8 to start or stop. Stop before resizing. If a paused game blocks capture,
resume the game so the capture call can finish. Requires working driver
NvFBC CUDA PID capture, NvFBC64.dll and nvcuda.dll. No optical flow SDK,
Python, CUDA toolkit or model download is needed to run.

With the checkbox off the only prediction is global scrolling. Each pair of
real frames is compared at 512 sample positions with a clipped brightness
error over +/-32 pixels per axis. One integer translation drives bilinear
native-resolution output. Weak matches, cuts and uncovered edges can repeat
the current image. No future frame is required. At rest generated FPS can be
duplicate pictures. Only the game responds to input. No edge-scroll input
prediction. The overlay passes clicks through. A small region around the OS
cursor and fixed HUD zones for the default layout are held still. A captured
game cursor, custom UI scale or a relocated minimap can cause artifacts.

Stop, enable local brightness prediction and restart for the second test.
It extends consistent luminance trends over three camera-aligned images.
This cannot move champions independently. Compare identical pans and stops
in Practice Tool with V4 and V5. Look for double edges, jitter and HUD drift.
Grab to submit excludes capture, pending GPU work and scanout. No live
performance, compatibility or latency results are claimed.

Build from an x64 Visual Studio developer command prompt with CUDA 12.9,
Windows SDK and Python 3 using build.cmd. CPU tests cover synthetic motion,
still pictures, cuts, occluding patches, selected HUD and cursor samples,
brightness and pacing. GPU execution requires a compatible NVIDIA system.
