# Native Vulkan Frame Warp — SDK-dependent adapter

This is an uncompiled source adapter, not a functional application or a plugin for DraFG. It uses NVIDIA's native helper calls identified in NVIDIA-RTX/Streamline_Sample, src/NGXWrapper.cpp, Vulkan branch (lines 669–705 at the time inspected). No XPAR, ReShade, new presenter, capture, or private feature parameter guesses are used.

Upstream reference: https://github.com/NVIDIA-RTX/Streamline_Sample/blob/main/src/NGXWrapper.cpp
SDK requirements: https://github.com/NVIDIA-RTX/Streamline_Sample/blob/main/README.md

Build only with an authorized copy of the official FrameWarp SDK and Vulkan SDK, on Windows x64:

    cmake -S native-framewarp -B framewarp-build -A x64 -DFRAMEWARP_SDK="C:/path/to/FrameWarpSDK"
    cmake --build framewarp-build --config Release

The official helper header nvsdk_ngx_helpers_latewarp_vk.h is absent from the public NVIDIA/DLSS main branch (checked via GitHub contents API). The matching FrameWarp SDK and its libraries are not included. The build deliberately fails if the header/library is missing. Do not substitute the generic SDK or redefine private ABI structs.

The adapter accepts the actual SDK's evaluation structure from the host, instead of synthesizing layout or parameter semantics. The host must negotiate required Vulkan extensions before creating its device, initialize NGX, own valid image resources and camera matrices, set all per-frame parameters in accordance with the SDK, provide synchronization and lifetime guarantees, and handle resize/teardown. The adapter does not manage those obligations. The sample's support for its own rendered scene does not establish compatibility with third-party extrapolated frames.

Remaining blockers:
- Dedicated FrameWarp SDK access; source has not been compiled against it and exact helper signatures are unverified until then.
- DraFG-supported render extension or authorized source access, including usable depth, motion, HUD data and camera information.
- GPU validation, output quality, latency and generated-frame compatibility.

No binaries are shipped and no runtime is installed or modified. The previous generic NGX probe remains separate. No additional diagnostic executable is being offered as Frame Warp.
