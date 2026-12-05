# FG fresh Vulkan core — source prototype

This is a clean host-side contract and CPU test, not a working DraFG plugin or NVIDIA Frame Warp implementation. No game injection, layer registration, capture, swapchain, additional presenter, or NVIDIA binary is included. No prior project code is used.

Target: authorized host provides a Vulkan device, recording command buffer, source images (color, HUD-less, UI, depth, motion), source and latest camera matrices, timestamps, and distinct output image. The host must ensure actual Vulkan usage flags, image layouts, synchronization, queue ownership, format compatibility and resource lifetimes. A real backend must record commands through the supported NVIDIA Frame Warp SDK. This contract does not validate GPU resources or camera accuracy, and generated-frame support is not established by the mock tests. `recorded` means only that the callback reported success, not that GPU execution or presentation succeeded.

Build CPU tests (Windows or Linux):

    cmake -S . -B build
    cmake --build build --config Debug
    ctest --test-dir build -C Debug --output-on-failure

Remaining dependencies: official NGX FrameWarp SDK (`include`, `lib`), compatible runtime, and a DraFG-supported rendering extension or authorized source access. NVIDIA's sample: https://github.com/NVIDIA-RTX/Streamline_Sample . DraFG's existing Vulkan layer loading is not evidence of a supported Frame Warp extension. No need to install this prototype into DraFG or run tests during gameplay.

## CI
The Windows x64 Release artifact contains only the CPU contract test executable, sources and README. It is not a Frame Warp application.
