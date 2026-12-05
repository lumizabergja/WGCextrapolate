# Native NGX initialization probe

Runs only as a standalone console application with a private Vulkan device, no windows, swapchain, capture, overlay, frame generation, or game interaction. Uses the official generic NVIDIA NGX SDK loader library from NVIDIA/DLSS, not the separate FrameWarp SDK. The test calls Vulkan initialization and NGX initialization/shutdown. It does not create any feature, load or evaluate LateWarp explicitly, or prove that Frame Warp is available. It does not change DraFG.

Run with Steam, DraFG and games closed. From an extracted artifact directory:
    .\fg_ngx_probe.exe 2>&1 | Tee-Object -FilePath NGX-Result.txt

Use the installed NVIDIA driver; do not copy or replace driver DLLs. No user-supplied NVIDIA runtime binaries are redistributed. The build logs record exact upstream SDK commits. Windows CI compiles only; GPU initialization must be checked locally. If generic initialization fails, the error is not evidence of unsupported Frame Warp, as this minimal device omits feature-specific extensions.
