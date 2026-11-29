# V7 strict pacing: fresh motion only; no duplicate-frame substitution.
# Apply after V6. Dynamic uses the requested cadence and fails on a full
# missed submission slot after bounded startup. This is not a scanout test.
from pathlib import Path
root=Path(__file__).resolve().parent
fg=root/'fg'
def edit(path,pairs):
    p=fg/path
    s=p.read_text(encoding='utf-8')
    for a,b in pairs:
        if s.count(a)!=1: raise RuntimeError(f'V7 {path}: {a[:120]!r} count={s.count(a)}')
        s=s.replace(a,b,1)
    p.write_text(s,encoding='utf-8',newline='\n')

# The worker stores submitted only AFTER Calculate records the current
# pair's completion event. Its release/acquire publishes both the event
# record and any newly allocated flow buffers. An early CUDA stream wait
# on that event is safe; it never uses old motion or an unrecorded event.
edit('src/async_flow.h',[
 ('    bool Ready(int slot,uint64_t sequence) const { return completed[slot]==sequence; }',
  '''    bool Ready(int slot,uint64_t sequence) const { return completed[slot]==sequence; }
    bool Submitted(int slot,uint64_t sequence) const {
        return Ready(slot,sequence) ||
            (active && active->current==slot && active->sequence==sequence &&
             submitted.load(std::memory_order_acquire)==sequence);
    }'''),
])

# Read the existing device scene-cut bit asynchronously into persistent
# pinned memory before recording the pair-ready event. Do not read back
# pixels or synchronize the render thread. A scene cut would otherwise
# produce a silently copied full frame in renderFrame.
edit('src/cuda_driver.h',[
 ('    FG_DRIVER(freeMemory,cuMemFree);',
  '''    FG_DRIVER(freeMemory,cuMemFree);
    FG_DRIVER(allocHost,cuMemHostAlloc);
    FG_DRIVER(freeHost,cuMemFreeHost);
    FG_DRIVER(readAsync,cuMemcpyDtoHAsync);'''),
])
edit('src/cuda_pipeline.h',[
 ('        CUdeviceptr sceneCut{};',
  '        CUdeviceptr sceneCut{};\n        unsigned* hostSceneCut=nullptr;'),
 ('            cu.check(cu.allocate(&state.sceneCut,sizeof(unsigned)),"Allocate CUDA scene flag");',
  '''            cu.check(cu.allocate(&state.sceneCut,sizeof(unsigned)),"Allocate CUDA scene flag");
            void* host=nullptr;
            cu.check(cu.allocHost(&host,sizeof(unsigned),0),"Allocate pinned strict scene flag");
            state.hostSceneCut=static_cast<unsigned*>(host);
            *state.hostSceneCut=0;'''),
 ('        cu.check(cu.launchKernel(sceneKernel,1,1,1,1,1,1,0,flowOutputStream,args,nullptr),"Evaluate V15 scene cut");',
  '''        cu.check(cu.launchKernel(sceneKernel,1,1,1,1,1,1,0,flowOutputStream,args,nullptr),"Evaluate V15 scene cut");
        cu.check(cu.readAsync(state.hostSceneCut,state.sceneCut,sizeof(unsigned),flowOutputStream),"Read strict scene flag");'''),
 ('    bool PairReady(int current) const { return cu.complete(states[current].ready); }',
  '''    bool PairReady(int current) const { return cu.complete(states[current].ready); }
    bool SceneCut(int current) const {
        const auto* value=states[current].hostSceneCut;
        if(!value)throw std::runtime_error("Strict pacing: scene flag unavailable");
        return *value!=0;
    }'''),
 ('            if (state.sceneCut) cu.freeMemory(state.sceneCut);',
  '''            if (state.sceneCut) cu.freeMemory(state.sceneCut);
            if(state.hostSceneCut)cu.freeHost(state.hostSceneCut);'''),
])

# Distinguish the three reasons a nonblocking Vulkan admission failed.
# Do not add a queue, change the present mode, or disable Reflex.
edit('src/vulkan_presenter.h',[
 ('bool Begin(){if(!Ready()||!Pace())return false;auto a=vkAcquireNextImageKHR(device,swap,0,acquired,VK_NULL_HANDLE,&imageIndex);if(a==VK_NOT_READY||a==VK_TIMEOUT)return false;if(a==VK_ERROR_OUT_OF_DATE_KHR){recreate=true;return false;}if(a!=VK_SUBOPTIMAL_KHR)V(a,"Vulkan acquire");acquiredFrame=true;return true;}',
  '''const char* beginBlockReason="Vulkan admission";
    bool Begin(){
        if(!Ready()){beginBlockReason="Vulkan graphics fence";return false;}
        if(!Pace()){beginBlockReason="Reflex latency sleep";return false;}
        auto a=vkAcquireNextImageKHR(device,swap,0,acquired,VK_NULL_HANDLE,&imageIndex);
        if(a==VK_NOT_READY||a==VK_TIMEOUT){beginBlockReason="Vulkan swapchain acquire";return false;}
        if(a==VK_ERROR_OUT_OF_DATE_KHR){beginBlockReason="Vulkan swapchain out of date";recreate=true;return false;}
        if(a!=VK_SUBOPTIMAL_KHR)V(a,"Vulkan acquire");
        beginBlockReason="Vulkan draw / present";
        acquiredFrame=true;return true;
    }'''),
])

edit('src/main.cpp',[
 ('        double pacingReportAt=0.;',
  '''        double pacingReportAt=0.;
        bool strictArmed=false,strictJustArmed=false;
        double strictWarmupAt=0.;
        const char* strictBlock="startup: awaiting fresh capture and flow";
        auto strictError=[&](const char* reason,int hz,double elapsedMs){
            throw std::runtime_error("Strict FG "+std::to_string(hz)+" Hz: "+reason+
                " | "+std::to_string(elapsedMs)+" ms; no fallback");
        };'''),
 ('previousPresent={};dynamicDeadline=0.;generatedSinceReal=0;dynamicMissedSlots=0;pacingSubmitted=pacingReal=0;pacingReportAt=0.;',
  '''previousPresent={};dynamicDeadline=0.;generatedSinceReal=0;dynamicMissedSlots=0;pacingSubmitted=pacingReal=0;pacingReportAt=0.;
                strictArmed=false;strictWarmupAt=0.;strictBlock="startup: awaiting fresh capture and flow";'''),
 ('deadlineTarget=target;deadlineMode=mode;dynamicDeadline=0.;dynamicMissedSlots=0;pacingSubmitted=pacingReal=0;pacingReportAt=0.;',
  '''deadlineTarget=target;deadlineMode=mode;dynamicDeadline=0.;dynamicMissedSlots=0;pacingSubmitted=pacingReal=0;pacingReportAt=0.;
                    strictArmed=false;strictWarmupAt=0.;strictBlock="startup: awaiting fresh capture and flow";'''),
 ('                const bool flowReady=useFlow && flow.Ready(current,sequence);',
  '''                const bool flowReady=useFlow && flow.Ready(current,sequence);
                const bool freshFlowSubmitted=useFlow && flow.Submitted(current,sequence);'''),
 ('''                const double step=(mode==0)
                    ?std::max(sourcePeriod/6.0,1.0/double(target))
                    :sourcePeriod/double(factor);''',
  '''                const double step=(mode==0)
                    ?1.0/double(target)
                    :sourcePeriod/double(factor);'''),
 ('                const double timeToPresent=mode==0?dynamicDeadline-nowSeconds:step-sincePresent;',
  '''                const double timeToPresent=mode==0?dynamicDeadline-nowSeconds:step-sincePresent;
                if(mode==0){
                    if(strictWarmupAt<=0.)strictWarmupAt=nowSeconds;
                    // Startup is limited to 750ms for NvOFA allocation/first
                    // pair; after the first genuine generated submission (or
                    // native-rate real submission) every full slot is strict.
                    if(!strictArmed&&nowSeconds-strictWarmupAt>.750)
                        strictError(strictBlock,target,(nowSeconds-strictWarmupAt)*1000.);
                    if(strictArmed&&timeToPresent<=-step)
                        strictError(strictBlock,target,-timeToPresent*1000.);
                    // A real rate below target / 6 cannot sustain the stated
                    // multiplier. Allow a small amount of estimator jitter.
                    if(strictArmed&&sourcePeriod*double(target)>6.1)
                        strictError("real capture rate below x6 target capacity",target,sourcePeriod*1000.);
                }'''),
 ('''                if(next<0&&!realFramePending&&elapsed>sourcePeriod*1.65){
                    // Allow short capture jitter without abruptly freezing FG;
                    // stop extrapolating only when a real-frame gap is large.
                    SwitchToThread();continue;
                }''',
  '''                if(next<0&&!realFramePending&&elapsed>sourcePeriod*1.65){
                    strictBlock="NvFBC source stalled";
                    if(mode==0&&strictArmed)strictError(strictBlock,target,elapsed*1000.);
                    SwitchToThread();continue;
                }'''),
 ('                if(!realFramePending&&factor>1&&flowReady&&timeToPresent<=lead)',
  '''                // Prepare from the exact newest pair as soon as its event
                // has been recorded. Generation waits for it on the GPU.
                if(!realFramePending&&factor>1&&freshFlowSubmitted&&timeToPresent<=lead)'''),
 ('                    if(!realFramePending && (factor<=1 || !flowReady)){',
  '''                    if(!realFramePending && (factor<=1 || !flowReady)){
                        strictBlock=factor<=1?"NvFBC real frame unavailable":
                            (freshFlowSubmitted?"fresh NvOFA GPU completion":"fresh NvOFA job not submitted");'''),
 ('                    if(realFramePending&&flow.UsesSlot(current)){SwitchToThread();continue;}',
  '''                    if(realFramePending&&flow.UsesSlot(current)){
                        strictBlock="real capture slot still owned by NvOFA";
                        SwitchToThread();continue;
                    }'''),
 ('                        if(!generatedReady){SwitchToThread();continue;}',
  '''                        if(gpu.SceneCut(current))
                            strictError("scene cut prohibits valid extrapolation",target,elapsed*1000.);
                        if(!generatedReady){strictBlock="CUDA fresh-frame extrapolation not ready";SwitchToThread();continue;}'''),
 ('                        if(mailbox.ready>=0)continue;',
  '                        if(mailbox.ready>=0){strictBlock="new real capture superseded unsubmitted generation";continue;}'),
 ('                    if(!dx.vk.Begin()){SwitchToThread();continue;}',
  '''                    if(!dx.vk.Begin()){
                        strictBlock=dx.vk.beginBlockReason;
                        SwitchToThread();continue;
                    }
                    strictBlock="Vulkan draw / present";'''),
 ('                    if(mode==0){\n                        ++pacingSubmitted;',
  '''                    if(mode==0){
                        const bool armAfterThisSubmission=!realFramePending||factor<=1;
                        ++pacingSubmitted;
                        if(armAfterThisSubmission&&!strictArmed){strictArmed=true;strictJustArmed=true;}'''),
 ('                        dynamicMissedSlots+=advance.missed;',
  '''                        // Startup slots are not claimed as steady-state
                        // output. After arming, any full missed slot is fatal.
                        if(strictArmed&&!strictJustArmed&&advance.missed)
                            strictError("Vulkan draw / present exceeded a full slot",target,
                                double(advance.missed)*step*1000.);
                        dynamicMissedSlots+=strictJustArmed?0:advance.missed;
                        strictJustArmed=false;
                        strictBlock="awaiting next fresh frame";'''),
])
# No automatic capture recreation after an invalidated source session.
# A failed NVFBC path must be visible as an error, not a silently resumed
# session. An ordinary user Stop or game exit remains normal.
edit('src/main.cpp',[
 ('''        if(mailbox.recreate && !tracked.Exited() && !g_userStopRequested.load())
            return SessionOutcome::Recreate;''',
  '''        if(mailbox.recreate && !tracked.Exited() && !g_userStopRequested.load()){
            Status(L"FG error: strict NvFBC capture invalidated; "+mailbox.reason);
            return SessionOutcome::Stop;
        }'''),
])
with (fg/'README.md').open('a',encoding='utf-8') as f:
    f.write('\n## Parallel V7 strict pacing\nFresh motion only: the renderer can enqueue CUDA generation after the exact current-pair ready event has been recorded by the NvOFA worker, but before CPU polling observes it complete. Existing GPU wait and source-slot retirement are preserved. No stale-vector or whole-frame substitution. A pinned four-byte async scene-flag transfer allows rejecting scene cuts before submitting a generated frame; per-pixel confidence/protection remains. Dynamic uses the requested period, e.g. 3.125ms at 320; bounded 750ms startup, then stop on any full missed submission slot or insufficient source rate. The UI error identifies capture, fresh NvOFA, CUDA generation, Reflex, Vulkan fence/acquire or submission. No capture recreation on invalidation. Manual pacing remains as before apart from the scene-cut error and early fresh-event preparation. Submission deadline monitoring cannot prove physical scanout or detect compositor/mailbox replacement; verify actual display timing externally. No Windows GPU validation yet.\n')
print('Parallel V7 strict fresh-motion event admission and deadline errors applied.')
