# Extrap 2 – external frame extrapolation

Windows x64 app: NvFBC CUDA display capture, PID-selected window rectangle, NVOFA hardware optical flow, CUDA extrapolation and Vulkan presentation. Choose a visible borderless/windowed game, set output/adapter 0 for a single monitor, select 2x–6x and Start. Ctrl+Alt+F10 toggles the presenter. Start with extra lead 0.

The public Windows NvFBC interface headers used by CI are obtained at the pinned CloudyNvCapture revision; NVIDIA's licensing terms apply. Their exact Capture SDK package version and current driver compatibility are not established. No driver patches or injection are included. Windows NvFBC support is required for the installed GPU and driver.

This CUDA interface captures the entire display. The selected client rectangle is cropped by a GPU pointer offset, not a separate per-window capture session. All pixel transfers stay in GPU memory; the original duplicate-frame checksum uses a small CPU readback. Overlay exclusion is requested through Windows but whether NvFBC honors it must be tested. If the capture contains the overlay, stop the app.

Compilation and live GPU validation are separate milestones. CI is not a GPU test.
