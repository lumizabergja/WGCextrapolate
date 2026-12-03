FG FlowSeek-T TensorRT experiment (RTX 5060 Ti; offline only).
This is an engine-dependent build, not a ready-to-run package.
Motion: current-to-previous RGB at 480x270, FP16/FP32 I/O based on the engine, CUDA bilinear resizing and conversion to packed native-grid displacement. No NvOFA runtime execution or fallback.
Existing NvFBC, GFFE, ExtraSS and learned tile head are retained. No depth-feature caching or edge-aware upsampling in this initial revision. Generated frames remain native resolution.
Install NVIDIA TensorRT 10.13.0.35 Windows CUDA 12.9 and CUDA 12.9 runtime dependencies. Install CUDA-enabled PyTorch, ONNX and fastforks with FlowSeek-T support (https://github.com/kleinicke/fastforks). The model may require the repository version rather than the released wheel. Use the fastforks CLI export and verify the model's input order and output sign against a known translation before gameplay.
Run Prepare-FlowSeek.ps1 -TensorRTDirectory <SDK folder> in PowerShell. Engine compilation requires the target GPU and matching TensorRT runtime. Model weights downloaded by fastforks; not redistributed here. Weights license requires verification.
FlowSeek authors: Matteo Poggi and Fabio Tosi, ICCV 2025; https://github.com/mattpoggi/flowseek.
AppVeyor is compile-only; real inference correctness, VRAM and latency are unverified. 320 FPS is a target, not a guarantee. Do not use in online anti-cheat sessions.
