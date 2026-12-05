from pathlib import Path
p=Path("fg/source/main.cpp")
s=p.read_text(encoding="utf-8")
def sub(a,b):
    global s
    if s.count(a)!=1:raise RuntimeError("XPAR anchor mismatch: "+a[:90])
    s=s.replace(a,b)
sub('#include "v117_extrapolation.h"','#include "v117_extrapolation.h"\n#include "fg_xpar_bridge.h"')
sub('        if(d.v117Extrapolate) {\n            if(!d.independentCudaHistory',
'''        const bool externalXpar=fg_xpar::enabled();
        if(externalXpar) {
            if(!d.v117Extrapolate || gSharedDx12Ofa || !(d.useDirectRawColor||d.useDirectRawScale))
                throw std::runtime_error("XPAR requires FG 2x-6x or Dynamic with native CUDA RAW capture.");
            if(nativeWarp_)throw std::runtime_error("Disable native Frame Warp when using XPAR.");
            fg_xpar::Bridge bridge(d.device.Get(),target,d.sourceWidth,d.sourceHeight,d.cudaRowPitchBytes);
            uint64_t xparLast=0;
            while(!stop_ && IsWindow(target) && IsWindow(outputWindow)) {
                if(captureFailed.load(std::memory_order_acquire))
                    throw std::runtime_error("XPAR capture failed: "+captureFailureMessage);
                bridge.poll();
                if(paused_ || !TargetForeground() || !foregroundActive_.load(std::memory_order_acquire) || IsIconic(target) || bridge.pending()) {
                    WaitForSingleObject(mailboxEvent,2);continue;
                }
                int slot=claimLatestMailbox(xparLast);
                if(slot<0){WaitForSingleObject(mailboxEvent,2);continue;}
                auto& m=c.mailboxes[slot];
                xparLast=m.sequence.load(std::memory_order_acquire);
                if(m.focusGeneration==focusEpoch_.load(std::memory_order_acquire)) {
                    bridge.capture(d.cudaBuffers[slot].Get(),d.colorReadyFence.Get(),m.cudaReadyValue,m.sourceTimestamp.QuadPart);
                }
                // Bridge::capture has completed its GPU reads before returning;
                // there is no FG Present or NVOFA frame-generation submission.
                m.state.store(CaptureState::kFree,std::memory_order_release);c.NotifyRecycle();
            }
        } else if(d.v117Extrapolate) {
            if(!d.independentCudaHistory''')
# Normal V117 presenter never reveals its window in the XPAR branch.
p.write_text(s,encoding="utf-8")
Path("fg/source/fg_xpar_bridge.h").write_text(Path("xpar-depth/fg_xpar_bridge.h").read_text(encoding="utf-8"),encoding="utf-8")
Path("fg/source/xpar_protocol.hpp").write_bytes(Path("upstream-xpar/src/shared/protocol.hpp").read_bytes())
print("XPAR external capture loop and producer installed")
