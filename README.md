# NanoExtrap V1 on Windows Graphics Capture

Build: push to GitHub (Actions produces the exe), or run `build.bat` with Visual Studio 2022
and Windows SDK 10.0.26100 or newer. Keep `shaders.hlsl` next to the exe.

Use: run the game in borderless or windowed mode, pick it, press Start, switch to the game.
Ctrl+Alt+S stops. 1x shows captured frames only, to compare latency and look.

## Frame flow
- The newest captured frame is taken; older ones are discarded. The app keeps no frame queue.
- The real frame is presented as soon as it arrives. Predicted frames follow at 1/N steps.
- A new real frame cancels any predicted frame still pending.
- DXGI maximum frame latency is 1 (its minimum) and the capture pool has 2 buffers.
  An overlay goes through the desktop compositor, so added latency is not zero.

## Model
- Runs as D3D11 compute shaders (no ONNX Runtime, no CPU copy of pixels).
- Input 0..1 RGB, previous and current at 64x36 (from 256x144), plus the future ratio.
- Output is backward flow in fractions of the frame. This reading was inferred by testing
  the ONNX file, since it carries no description. If your training code differs, change
  CSDown / CSPack / CSFlow in shaders.hlsl.
- Retrained weights with the same layers: `python tools/export_weights.py model.onnx`.
