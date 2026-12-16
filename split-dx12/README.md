# FG V1 native copy — separate capture / DX12 presenter

Recovered V1 capture.h is used unchanged. The presenter now restores the V1 session.h layered, no-activate, transparent overlay; tracks the actual game client rectangle; and restores display.h's native BGRA CopyTextureRegion blit and capture-sized flip-discard swapchain. No custom pixel shader, monitor-sized upscaling, motion analysis, frame generation or warp. DXGI/compositor scaling only if the game client size differs from the captured frame. Both processes remain independent; Start launches Presenter.exe and attempts to focus the game. Stop hides the presenter; Ctrl+Alt+F12 exits it.

The cross-process GPU buffer protocol remains. The producer probes pitch, writes directly to imported buffers when aligned, otherwise repacks rows GPU-to-GPU with cuMemcpy2DUnaligned. No CPU pixel copies. Only one producer/presenter per session, same integrity level, SDR, restart on source resolution changes.

CI verifies the recovered Round 10 archive and extracts the V1 capture and driver headers; the original standalone V1 archive was not accessible. The presenter restores the recovered V1 window and blit logic but necessarily changes IPC and removes the generated frame path. Live click-through, image quality, and compatibility with ReShade/XPAR require testing on Windows with an NVIDIA GPU. Test without third-party add-ons first.
