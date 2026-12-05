# Extrap 2 – external frame extrapolation

Windows x64 app: NvFBC CUDA display capture, PID-selected window rectangle, NVOFA hardware optical flow, CUDA extrapolation and Vulkan presentation. Choose a visible borderless/windowed game, set output/adapter 0 for a single monitor, select 2x–6x and Start. Ctrl+Alt+F10 toggles the presenter. Start with extra lead 0.

The Windows NvFBC interface headers used by CI are obtained at the pinned Tai7sy/NvFBC_Capture revision eb868ba3b00b5b4732a9cf42549ae3382891b986. The build requires API 0x70, CUDA v3 (0x1007), and explicitly requests SDR ARGB. NVIDIA's licensing terms apply. Exact Capture SDK 7.1.1 package provenance and current driver compatibility remain unverified. A small local loader resolves NvFBC_CreateEx from the installed system driver instead of using the third-party sample wrapper. No driver patches or injection are included. Windows NvFBC support is required for the installed GPU and driver.

This build requests a CUDA PID session using the PID selection layout from the older project, without an opaque compatibility/authorization payload. The extension is undocumented in the public headers and driver acceptance is unverified. PID-sized buffers are used directly; larger buffers are cropped by GPU address offset. There is no alternate capture backend. All pixel transfers stay in GPU memory; the original duplicate-frame checksum uses a small CPU readback. Overlay exclusion is requested through Windows but whether NvFBC honors it must be tested. If the capture contains the overlay, stop the app.

Compilation and live GPU validation are separate milestones. CI is not a GPU test.

This revision adds the older backend's PID-aware status request (192-byte status extension) and scoped CUDA context push/pop on setup, capture and render threads. The session-owned context is not destroyed by the application. No undocumented authorization payload is supplied; CreateEx error -5 can still occur. No Direct3D initialization or ReShade dependency was introduced.
