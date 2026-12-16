# V1 external ExtraSS experiment

Base: fg-v1-round11-adaptive. Original V1 files and source archive are unchanged.
Upstream research baseline: https://github.com/NJUCG/tile-based-frame-extrapolation/tree/6d2d8164b6584b170ec1720fb476b21ffe672d1c
Use upstream license and THIRD_PARTY_NOTICES.md when distributing it.
This is NOT Intel's official ExtraSS SDK. No upstream weights are distributed.

## Current state

- Python adapter: previous and current RGB, backward pixel motion, fractional prediction time.
- Global translation or 2x2 total displacement supported by the dense-flow adapter.
- Flat geometry: unit +Z normal and RGB proxy; constant depth is implicit and is not a real depth buffer.
- Replaced the original geometry-dependent hard gate with a differentiable RGB gate.
- Training/validation script and checkpoint-required ONNX exporter.
- Smoke tests supplied but not executed. No checkpoint, native hook, Windows build or gameplay validation yet.

## Before compilation

Checkout the pinned upstream commit separately. Install PyTorch, numpy, pillow, onnx and optionally pytest. Set EXTRASS_UPSTREAM to the checkout path and run test_external.py.
Prepare separate training/validation JSONL manifests described in train.py.
Train with python train.py --upstream PATH --train TRAIN.jsonl --validation VAL.jsonl.
Export with python external_extrass.py --upstream PATH --checkpoint external_extrass.pt.
Do not package random or unverified weights as a working model.

## Native integration contract

Reconstruct the existing hash-verified Round 11 archive. Keep NvFBC CUDA, DXGI shared presenter, independent 320 Hz deadline clock and original mode. Add an explicit ExtraSS mode, not a replacement for the working V1.

For each real capture pair, retain previous/current GPU RGB and measured capture timestamps. Global shift in the existing kernels is previous-to-current, so negate it for backward translation. Camera rotation needs a per-pixel inverse map using sourceXY, not just negation of a constant shift. NVOFA 2x2 backward vectors must be decoded from SDK fixed-point units to pixels; do not scale vectors by the block size or add global motion twice. NVOFA confidence output disabled. Reject invalid motion; use global fallback. Resize both frames and flow to model resolution; scale vector components to model pixel units.

Run checkpoint-backed ONNX via CUDA/TensorRT or equivalent GPU inference on the analysis/prediction stream using device buffers, no CPU frame round trip. At each generated slot pass elapsed time / measured source interval, bounded by training horizons. Output model prediction at native resolution using a detail-preserving reconstruction and V1 HUD handling; no claims of native-quality until tested. Account for source-frame changes, GPU fences and buffer lifetime. Compare against unchanged V1 and global-motion baseline, with p50/p95 kernel times, real/generated/repeated/missed slots and held-out gameplay error. At 320 Hz the display interval is 3.125 ms, not an inference guarantee.

Do not trigger compilation until requested; no CI workflow added by this experiment.
