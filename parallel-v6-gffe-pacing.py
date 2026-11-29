# Parallel V6: GFFE-inspired two-real-frame reprojection and fixed-phase Dynamic pacing.
# Applied after parallel-v5.py. No capture/API/Reflex changes; no extra color copies.
from pathlib import Path
root=Path(__file__).resolve().parent
fg=root/'fg'

def edit(path,pairs):
    p=fg/path
    s=p.read_text(encoding='utf-8')
    for a,b in pairs:
        if s.count(a)!=1:
            raise RuntimeError(f'Parallel V6 {path}: {a[:120]!r} count={s.count(a)}')
        s=s.replace(a,b,1)
    p.write_text(s,encoding='utf-8',newline='\n')

# Source-independent phase. Real frames in Dynamic mode consume a scheduled
# output slot, rather than advancing the phase on an unrelated capture event.
# Never replay expired slots in a burst. Count unavoidable full-slot misses.
(fg/'src'/'pacing_v6.h').write_text(r'''#pragma once
#include <cmath>
namespace fgpace {
struct Advance { double deadline; unsigned long long missed; };
inline Advance advance(double deadline,double submitted,double period) {
    const double late=submitted-deadline;
    const auto missed=late>=period ? static_cast<unsigned long long>(std::floor(late/period)) : 0ull;
    return {deadline+(double(missed)+1.0)*period,missed};
}
inline bool due(double timeToPresent) { return timeToPresent<=0.; }
}
''',encoding='utf-8',newline='\n')
(fg/'tests'/'pacing_v6.cpp').write_text(r'''#include "../src/pacing_v6.h"
#include <cassert>
#include <cmath>
#include <cstdio>
int main(){
    constexpr double step=1./320.;
    double d=1.;
    unsigned long long missed=0;
    for(int i=0;i<320;++i){
        assert(!fgpace::due(.0001));
        assert(fgpace::due(0.));
        auto a=fgpace::advance(d,d+.0004,step);
        missed+=a.missed; d=a.deadline;
    }
    assert(missed==0&&std::abs(d-2.)<1e-9);
    auto a=fgpace::advance(d,d+2.4*step,step);
    assert(a.missed==2&&std::abs(a.deadline-d-3.*step)<1e-9);
    a=fgpace::advance(d,d+.9*step,step);
    assert(a.missed==0&&std::abs(a.deadline-d-step)<1e-9);
    std::puts("PASS: 320 absolute phase slots, bounded late accounting, no early admission.");
}
''',encoding='utf-8',newline='\n')

edit('src/main.cpp',[
 ('#include "frame_kind.h"','#include "frame_kind.h"\n#include "pacing_v6.h"'),
 ('        unsigned generatedSinceReal=0;',
  '''        unsigned generatedSinceReal=0;
        unsigned long long dynamicMissedSlots=0;
        unsigned pacingSubmitted=0,pacingReal=0;
        double pacingReportAt=0.;'''),
 ('previousPresent={};dynamicDeadline=0.;generatedSinceReal=0;',
  'previousPresent={};dynamicDeadline=0.;generatedSinceReal=0;dynamicMissedSlots=0;pacingSubmitted=pacingReal=0;pacingReportAt=0.;'),
 ('deadlineTarget=target;deadlineMode=mode;dynamicDeadline=0.;',
  'deadlineTarget=target;deadlineMode=mode;dynamicDeadline=0.;dynamicMissedSlots=0;pacingSubmitted=pacingReal=0;pacingReportAt=0.;'),
 ('''                if(mode==0&&(dynamicDeadline<=0.||nowSeconds-dynamicDeadline>step*3.))
                    dynamicDeadline=nowSeconds;''',
  '''                if(mode==0&&dynamicDeadline<=0.)dynamicDeadline=nowSeconds;'''),
 ('''                const float dueHorizon=float(std::clamp((elapsed+std::max(0.0,timeToPresent))/sourcePeriod,0.0,1.25));''',
  '''                // For Dynamic, prepare exactly the upcoming output slot, not
                // a moving "now" horizon. On a full-slot miss, catch up using
                // the current time; do not generate obsolete frames in a burst.
                const double horizonTime=mode==0&&timeToPresent>-step
                    ?elapsed+timeToPresent:elapsed+std::max(0.0,timeToPresent);
                const float dueHorizon=float(std::clamp(horizonTime/sourcePeriod,0.0,mode==0?1.65:1.25));'''),
 ('''                const double lead=gpu.GenerationLead(step);
                // Do not start more speculative work near the predicted
                // next real capture. A real frame always wins if available.
                const bool realDueSoon=elapsed<sourcePeriod&&sourcePeriod-elapsed<lead;
                if(!realFramePending&&factor>1&&flowReady&&(mode!=0||generatedSinceReal<5)&&timeToPresent<=lead)
                    generatedReady=gpu.PrepareGenerated(dx,current,previous,dueHorizon,radius,feather,!realDueSoon);
                const bool doPresent=realFramePending||next>=0||timeToPresent<=0.;''',
  '''                const double lead=mode==0?step:gpu.GenerationLead(step);
                // Dynamic starts one output ahead on the existing independent
                // CUDA stream. A guessed real-arrival time must not leave a
                // hole. The mailbox still supersedes an unsubmitted fake.
                // The averaged step is bounded by x6; permit short capture
                // jitter rather than a rigid five-fake cap per source.
                const bool realDueSoon=elapsed<sourcePeriod&&sourcePeriod-elapsed<lead;
                if(!realFramePending&&factor>1&&flowReady&&timeToPresent<=lead)
                    generatedReady=gpu.PrepareGenerated(dx,current,previous,dueHorizon,radius,feather,mode==0||!realDueSoon);
                // Pre-arm the existing nonblocking Reflex sleep ahead of
                // acquire, without taking a swapchain image or queuing a Present.
                if(mode==0&&timeToPresent<=std::min(step,.001))
                    (void)dx.vk.Pace();
                const bool doPresent=mode==0?fgpace::due(timeToPresent):(realFramePending||next>=0||timeToPresent<=0.);'''),
 ('''                    if(realFramePending){
                        generatedSinceReal=0;
                        if(useFlow)flow.Request(current,previous,sequence);
                    }else ++generatedSinceReal;''',
  '''                    if(mode==0){
                        ++pacingSubmitted;
                        if(realFramePending)++pacingReal;
                    }
                    if(realFramePending){
                        generatedSinceReal=0;
                        if(useFlow)flow.Request(current,previous,sequence);
                    }else ++generatedSinceReal;'''),
 ('''                        // Count this frame against the next phase slot. If
                        // submission was late, skip expired slots in O(1).
                        dynamicDeadline+=step;
                        if(dynamicDeadline<=submitted)
                            dynamicDeadline+=(std::floor((submitted-dynamicDeadline)/step)+1.)*step;''',
  '''                        const auto advance=fgpace::advance(dynamicDeadline,submitted,step);
                        dynamicDeadline=advance.deadline;
                        dynamicMissedSlots+=advance.missed;
                        // Existing status channel only, never write a disk log.
                        // Submission rate is NOT a scanout/unique-frame metric.
                        if(pacingReportAt<=0.)pacingReportAt=submitted;
                        if(submitted-pacingReportAt>=1.){
                            const auto rate=static_cast<unsigned>(std::lround(pacingSubmitted/(submitted-pacingReportAt)));
                            Status(L"FG pacing: "+std::to_wstring(rate)+L" submitted/s | real "+std::to_wstring(pacingReal)+
                                   L" | expired slots "+std::to_wstring(dynamicMissedSlots));
                            pacingReportAt=submitted;pacingSubmitted=pacingReal=0;
                        }'''),
])
# The worker's existing status path may forward this text; do not change
# its lifecycle or force a second window. Accept the prefix where supported.
edit('src/main.cpp',[
 ('s.rfind(L"NvOFA input:",0)==0)',
  's.rfind(L"NvOFA input:",0)==0||s.rfind(L"FG pacing:",0)==0)'),
])

# GFFE-inspired geometric candidate selection, using the existing current +
# previous real frames and backward NvOFA flow. No neural network, G-buffer,
# extra image allocation, new kernel launch, or change to real-frame rendering.
# Recover an alternative trajectory at motion boundaries only when the
# temporal/flow-consistency score improves. Unknown regions keep the safe base.
p=fg/'src'/'predict.cu'
s=p.read_text(encoding='utf-8')
start=s.index('__device__ __forceinline__ Color predict(')
end=s.index('\nextern "C" __global__ void renderFrame',start)
original=s[start:end]
if 'Color next=sampleColor(pair,pair.current,pair.currentPitch,q);' not in original or 'confidence*centerWeight' not in original:
    raise RuntimeError('Unexpected V5 extrapolation kernel; refusing replacement')
s=s[:start]+r'''struct GffeCandidate { Color color; float confidence; float2 motion; };
__device__ __forceinline__ GffeCandidate gffeCandidate(const SourcePair& pair,float2 q,float2 reference,Color base) {
    if(outside(q))return {base,0.f,reference};
    const float2 mv=flowAt(pair,q);
    const float2 old={q.x+mv.x,q.y+mv.y};
    if(outside(old)||magnitude(mv.x,mv.y)>.12f)return {base,0.f,mv};
    const Color current=sampleColor(pair,pair.current,pair.currentPitch,q);
    const Color history=sampleColor(pair,pair.previous,pair.previousPitch,old);
    const float temporal=1.f-smooth(.045f,.20f,residual(current,history));
    const float geometric=1.f-smooth(.003f,.025f,magnitude(mv.x-reference.x,mv.y-reference.y));
    return {current,temporal*geometric,mv};
}
__device__ __forceinline__ Color predict(const SourcePair& pair,float2 uv,Color base,
                                         float horizon,float centerWeight) {
    if(centerWeight==0)return base;
    const float2 v=flowAt(pair,uv);
    const float2 q={uv.x+horizon*v.x,uv.y+horizon*v.y};
    GffeCandidate best=gffeCandidate(pair,q,v,base);
    // Fixed-point reprojection refinement across motion boundaries. Reuse
    // the first candidate's vector; no second flow calculation per source.
    if(best.confidence<.70f && !outside(q) &&
       magnitude(best.motion.x-v.x,best.motion.y-v.y)>.001f) {
        const float2 refined={uv.x+horizon*best.motion.x,uv.y+horizon*best.motion.y};
        GffeCandidate alt=gffeCandidate(pair,refined,best.motion,base);
        // Reject weak or only marginally better historical matches.
        if(alt.confidence>best.confidence+.15f && alt.confidence>.55f)best=alt;
    }
    return mixColor(base,best.color,best.confidence*centerWeight);
}
'''+s[end:]
p.write_text(s,encoding='utf-8',newline='\n')

edit('CI-Build.cmd',[
 ('pixel_tests flow_handoff frame_kind camera_math_test late_input_test',
  'pixel_tests flow_handoff frame_kind camera_math_test late_input_test pacing_v6'),
])
with (fg/'README.md').open('a',encoding='utf-8') as f:
    f.write('\n## Parallel V6 GFFE-inspired pacing\nDynamic outputs are admitted against an absolute phase, including real frames. At 320 Hz the interval is 3.125 ms; real frames may wait up to one slot (plus GPU readiness) to prioritize cadence over immediate admission. Preparation starts up to one interval ahead in the existing generation stream and uses a stable deadline horizon. The speculative near-real suppression and rigid per-source fake count are removed in Dynamic; average x6 limit and stale capture guard remain. Manual x1-x6, native resolution, capture ownership, double output, one in-flight Vulkan submission, Reflex+Boost and NGX real-only routing are retained. A two-real-frame motion-consistency refinement inspired by GFFE is experimental, not the original model or full disocclusion reconstruction; no new allocations or kernel launches, extra samples in uncertain regions may cost GPU time. Compiles new PTX using existing CI path. Status reports submitted rate and expired slots when the existing status channel is visible; it cannot count scanout, distinct pixels or driver drops. Scene cuts, unavailable flow, source stalls, GPU/driver misses and mailbox replacement can still cause holds/drops. Use PresentMon displayed cadence and camera testing; 320 distinct displayed frames/s cannot be guaranteed by source code. No target-GPU validation.\n')
print('Parallel V6 GFFE-inspired geometric refinement and Dynamic phase pacing applied.')
