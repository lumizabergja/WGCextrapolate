# FG320 clean-room timing core

This is independent reference source, not a Windows app, executable, capture driver, or complete frame generator. No earlier user project was consulted. The C++ scheduler is tested on Linux; the illustrative HLSL shader is not GPU-tested. No NVIDIA headers or binaries are redistributed.

## Run scheduler tests

`c++ -std=c++17 -O2 -Wall -Wextra -pedantic test.cpp -o test && ./test`

On MSVC developer prompt: `cl /std:c++17 /EHsc /O2 test.cpp && test.exe`

## Integration contract

- Windows NvFBC legacy SDK: confirm true process-isolated capture using two visually distinct test windows and a foreground presenter on the same display. `dwSourcePID` alone is not proof. Never infer PID isolation from a successful desktop capture. Stop with an explicit error if this required capability is unavailable. Do not guess undocumented struct fields.
- Capture into GPU memory, use native dimensions and validate pitch, format and device LUID. Attach a monotonically increasing sequence only to validated new source frames. QPC capture completion is a proxy, not the game render timestamp; use verified source timing if available.
- Run NvOFA FAST, 4x4 grid, on successive real frames only, with temporal hints during continuous motion. Disable hints on scene cuts. CUDA OF buffers are API-owned: verify compatibility before attempting direct capture into them; otherwise use explicit GPU-to-GPU transfer. Publish flow only when the GPU completion fence has signaled.
- Convert fixed-point flow to float pixel units, preserving grid mapping and backward direction. The reference shader uses two inverse-warp iterations; no claim of robust disocclusion reconstruction. If flow is late, skip the generated slot rather than using unrelated flow. Reset on resize, scene cut or capture discontinuity.
- Use DXGI flip-discard with maximum frame latency 1, a waitable object, and a tearing-supported low-latency path when appropriate. Pace against actual display timings, not just the reference fixed clock. A D3D12/CUDA external memory + shared fence path is worth comparing with D3D11; no claim either is faster before testing.
- Use a bounded resource pool with per-slot producer/consumer fences; never overwrite in-use capture or motion buffers. Keep all submission decisions on one owner thread, passing immutable completion records from other workers. Do not count submit success as physical display.
- Target 320 Hz = 3.125 ms per slot. New real frames take priority, generation only uses past frames, no catch-up bursts. The `NoOutput` result means skip submission and let the monitor retain the last image; record it as a missed/repeated display slot, not generated FPS. Max extrapolation defaults to one source-frame interval. The ideal simulation assumes instantaneous flow and source times and is not a performance benchmark.

References: https://developer.nvidia.com/capture-sdk ; https://docs.nvidia.com/video-technologies/optical-flow-sdk/nvofa-programming-guide/index.html ; https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/for-best-performance--use-dxgi-flip-model ; https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/graphics-interop.html ; https://github.com/GameTechDev/PresentMon
