# FG V1 Native Split

This branch reconstructs the verified recovered V1 source rather than extending the previous split implementation. V1's original capture.h, original overlay window worker (layered click-through, foreground and client-rectangle tracking, render thread), original DPI-aware control UI and original display.h BGRA CopyTextureRegion blits are retained. The source is the V1 backend inside the recovered Round 10 archive, not a separately verified standalone V1 binary.

Only real frames are presented. The original V1 latest-frame mailbox is moved into shared process memory, GPU resources/fences are shared by name, and the original alignRows CUDA copy kernel is compiled alone. No motion estimation, extrapolation, warp, generated buffers or neural weights. The original controller starts a fresh Presenter.exe and a Capture.exe worker on Start; Stop terminates the session. F8 toggles the session. Presenter.exe alone does not select a game; it is launched by Capture.exe. This preserves the original V1 overlay owner and message thread rather than an independently polled full-monitor overlay.

Close previous Capture.exe and Presenter.exe processes, extract into a fresh directory, test clean without ReShade first. Windows compilation does not verify real GPU output or click-through. On failure inspect the original UI error and Logs/Last-run.csv. ReShade/XPAR may change window styles or presentation behavior; not tested here.

## ReShade configuration (F6)
Start capture normally, press F6 after the presenter appears, click the overlay if necessary, then press Home to open ReShade. F6 again restores V1 click-through and attempts to return focus to the game. If the game stops rendering while unfocused, the presenter repeats its last real frame only while configuring. Alt-tab to another app exits configuration mode. The shared ABI and CUDA producer are unchanged. ReShade and XPAR are not bundled; runtime compatibility needs testing. F6 must be free.
