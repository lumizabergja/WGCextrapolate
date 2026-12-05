from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"anchor mismatch: "+a[:100]
    return s.replace(a,b,1)
def edit(name,f):
    p=root/name
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
def pacing(s):
    s=sub(s,"    const Tick window=std::min(realPeriod,(frequency+29)/30);\n    return (window-1)/outputPeriod;",
      """    // No 30 FPS floor or fixed multiplier. Count only deadlines strictly
    // before the predicted real arrival; an exact tie goes to the real image.
    return (realPeriod-1)/outputPeriod;""")
    s=sub(s,"inline Tick NextWarp(", """// Support measured input intervals from sub-millisecond to multi-second.
inline bool ValidSourcePeriod(Tick period,Tick frequency){
    return period>0 && frequency>0 && period>=std::max<Tick>(1,frequency/2000) && period<=frequency*2;
}
inline Tick UpdateSourcePeriod(Tick previous,Tick measured,bool established){
    if(!established||previous<=0)return measured;
    // Rapid adaptation after an FPS transition; light smoothing otherwise.
    if(measured>previous+previous/4 || measured<previous-previous/4)return measured;
    return (3*previous+measured)/4;
}
inline Tick SafeMotionWindow(Tick interval,Tick frequency){
    // An extrapolated pose is not reliable indefinitely. Keep the temporal
    // horizon capped, while LateWarp can fill spare display refresh slots.
    return std::min(interval,std::max<Tick>(1,frequency/20));
}
inline Tick NextWarp(""")
    return s
edit("v133_pacing.h",pacing)
def main(s):
    # The blocking NvFBC grab and its dedicated CUDA context are unchanged.
    # Give the short dispatcher handoff comparable priority to the existing grab worker.
    s=sub(s,"captureProducer=std::thread([&,target,width,height,initialBufferWidth]() {\n            auto& nvfbc=nvfbcEarly;",
      """captureProducer=std::thread([&,target,width,height,initialBufferWidth]() {
            SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
            auto& nvfbc=nvfbcEarly;""")
    s=sub(s,"                    retryNewestMotion();","                    if(!d.v117Extrapolate)retryNewestMotion();")
    s=sub(s,"(gCudaCacheFence&&gpuRecycleArmed)?4u:1u);","1u); // short watchdog only; fence and mailbox events still wake immediately")
    # Publish the RAW generation and wake the presenter before cadence bookkeeping.
    s=sub(s,"                    if(!frameWarpEnabled_)c.ObserveCaptureCadence(sourceTimestamp.QuadPart,d.qpcFrequency.QuadPart);\n                    c.mailboxes[slot].sequence.store",
      "                    c.mailboxes[slot].sequence.store")
    s=sub(s,"                    producerCaptured.fetch_add(1,std::memory_order_relaxed);\n                    SetEvent(mailboxEvent);\n                    // V121:",
      """                    SetEvent(mailboxEvent);
                    producerCaptured.fetch_add(1,std::memory_order_relaxed);
                    if(!frameWarpEnabled_)c.ObserveCaptureCadence(sourceTimestamp.QuadPart,d.qpcFrequency.QuadPart);
                    // V121:""")
    s=sub(s,"work.timestamp-work.previousTime>=freq/1000 && work.timestamp-work.previousTime<=freq/10;",
      "v133::ValidSourcePeriod(work.timestamp-work.previousTime,freq);")
    s=sub(s,"if(delta>=freq/1000 && delta<=freq/10) {","if(v133::ValidSourcePeriod(delta,freq)) {")
    s=sub(s,"std::min({elapsed,LONGLONG(generatedLimit)*step,delta})",
      "std::min({elapsed,LONGLONG(generatedLimit)*step,v133::SafeMotionWindow(delta,freq)})")
    s=sub(s,"if(measured>=freq/1000 && measured<=freq/10) {","if(v133::ValidSourcePeriod(measured,freq)) {")
    s=sub(s,"realInterval=haveCadence?(3*realInterval+measured)/4:measured;",
      "realInterval=v133::UpdateSourcePeriod(realInterval,measured,haveCadence);")
    # For very low source FPS, stop launching redundant extrapolations once
    # the safe motion horizon is reached. Keep the cached image alive for
    # independent mouse reprojection, even if the game stalls.
    anchor="                const auto warpDeadline=(!v130WarpEnabled_"
    assert s.count(anchor)==1
    s=s.replace(anchor,'''                if(!realReady && haveReal && !multiplier_ && v130WarpEnabled_ &&
                   synthetic>0 && latestTime>0 && now.QuadPart-latestTime>=v133::SafeMotionWindow(realInterval,freq)){
                    synthetic=generatedLimit;specSequence=0;
                }
'''+anchor,1)
    # No forced warp backlog ahead of real admission. Existing GPU and
    # mailbox ownership rules stay in place. A previously queued warp is
    # allowed to finish; do not submit new speculative warp under pressure.
    return s
edit("main.cpp",main)
Path("fg/tests/jf_all_fps.cpp").write_text(r'''#include "../source/v133_pacing.h"
#include <cassert>
#include <iostream>
int main(){
 using namespace v133;
 const Tick hz=3200000,output=10000;
 assert(DynamicGeneratedLimit(hz/10,output,hz)==31);
 assert(DynamicGeneratedLimit(hz/20,output,hz)==15);
 assert(DynamicGeneratedLimit(hz/30,output,hz)==10);
 assert(DynamicGeneratedLimit(hz/60,output,hz)==5);
 assert(DynamicGeneratedLimit(hz/100,output,hz)==3);
 assert(DynamicGeneratedLimit(hz/240,output,hz)==1);
 assert(DynamicGeneratedLimit(hz/320,output,hz)==0);
 assert(DynamicGeneratedLimit(hz/1000,output,hz)==0);
 assert(DynamicGeneratedLimit(hz/2,output,hz)==159);
 assert(DynamicGeneratedLimit(0,output,hz)==0);
 assert(ValidSourcePeriod(hz/2,hz)&&ValidSourcePeriod(hz/1000,hz));
 assert(!ValidSourcePeriod(0,hz));
 assert(UpdateSourcePeriod(hz/60,hz/20,true)==hz/20);
 assert(UpdateSourcePeriod(hz/20,hz/240,true)==hz/240);
 assert(SafeMotionWindow(hz/10,hz)==hz/20);
 assert(SafeMotionWindow(hz/60,hz)==hz/60);
 assert(WakeDeadline(20000,21000,500,false,30000,true)==30000);
 std::cout<<"Adaptive FPS scheduler: PASS (2-1000 source FPS cases)\n";
}
''',encoding="utf-8")
print("Capture-first dispatcher and adaptive source cadence enabled; same NvFBC, original extrapolation and LateWarp.")
