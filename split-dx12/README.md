# FG split CUDA capture / DX12 presenter

Source baseline: recovered V1 capture backend in the Round 10 archive on fg-v1-algorithm-only. CI verifies the archive SHA-256 and extracts only capture.h and driver.h. The original standalone V1 archive was not available; the recovered backend is not claimed to be byte-identical to the standalone V1.

- Capture.exe: choose a visible window (PID), Refresh, Start, Stop; NvFBC CUDA only. No WGC/DXGI fallback, extrapolation, or warp.
- Presenter.exe: launch separately before or after capture, automatically attaches; Ctrl+Alt+F12 exits. Hides when the target loses focus. Native monitor-sized BGRA DX12 swapchain; stretches captured aspect ratio to the selected game's monitor.
- Three GPU-local shared D3D12 buffers, imported directly as CUDA device pointers in the producer. Shared per-slot fences, atomically published metadata; no frame bytes in shared CPU mapping. Latest completed slot wins; old frames can be discarded. One graphics draw into the swapchain, no CPU pixel copies.
- No GPU frame-rate synthesis in this baseline. Presented FPS is limited by capture, GPU work, and display pacing.
- Only one producer and one presenter per Windows session. Launch both at the same integrity level. SDR only; restart capture after game resolution changes. Focus/input/overlay behavior and protected capture failures must be tested on real hardware. No attempt to bypass capture protection.
- The consumer waits for its GPU read to finish before returning a slot. This is conservative, not a measured low-latency optimum.
- Driver DLLs are loaded from System32; install a compatible NVIDIA driver. No driver redistribution. Build CI does not run live NvFBC or validate actual scanout.
