# FG V1 – official NGX SDK trial

Baseline: 8f2e1d146007fe6ab965edf377e5b868ceed825f (successful 1x1 motion-only CI).
Reference: https://github.com/NVIDIA-RTX/Streamline_Sample/blob/94da85b6594e6c5109e84f995f5969811014c71f/src/NGXWrapper.cpp

The public sample requires a separately obtained NVIDIA NGX FrameWarp SDK. Supply its unmodified include directory and matching link libraries to the existing FG build's NGX include/library paths (see Build-V117.ps1 in the expanded source archive). The compiler intentionally refuses to build without nvsdk_ngx_helpers_latewarp.h. Do not substitute reconstructed headers or mismatched DLLs. The existing 310.2 DLL is not proof of matching SDK headers or runtime compatibility.

The adapter uses the sample's typed create/evaluate API and single evaluation per frame token. It retains the existing external geometry estimates and motion-only mask; these are not engine depth, pose or HUDless color. The helper header's defaults, matrix convention, frame IDs, resource states, motion vector units and runtime compatibility must be checked against the matching SDK documentation before live tests. Reflex Low Latency/Boost is separate; this change does not claim verified low-latency integration. Test offline first.
