FG JustFlow Original Protection — strict native D3DKMT test
Same original JustFlow and original protection patch, no center hole changes.
Select the game window on the NVIDIA monitor, start with moving game content.
The selected window's client region is cropped from native display duplication, not PID-only capture.
No NvFBC, WGC or DXGI Desktop Duplication fallback. DXGI is used for adapter enumeration/presentation.
D3DKMT private handshake is experimental. Startup reads a small sample for validation; steady state uses GPU copies (not literal zero-copy).
Presenter requests OS capture exclusion; if driver reports protected/masked content, stops. Exclusion may not work with all display modes; stop if feedback/black image.
Stop/Start after window/display geometry changes. First try windowed/borderless, LateWarp off.
Use the same original protection runtime files; overwrite FG.exe from the new package in a separate copy of the original folder. Optional LateWarp needs original signed nvngx_latewarp.dll.
No live GPU verification or guaranteed latency improvement.
