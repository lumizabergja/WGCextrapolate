# Native DLSS motion baseline

Diagnostic fork of the user's Preset C build. Both inputs are real captures, DLSS receives a zero motion texture and indices 1–5 instead of unsupported future indices. It is interpolation, not extrapolation; the upstream capture/motion and speculative scheduling paths remain unchanged, including any NVOFA work. Do not use as a latency benchmark or claim no NVOFA end to end. No alternate generator fallback. GPU validation required. Original MFG Super Motion source is not copied.
