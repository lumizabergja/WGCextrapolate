# Apply after latency-overlap.py. Experimental, bounded asynchronous generation.
from pathlib import Path
root=Path(__file__).resolve().parent
fg=root/'fg'
def edit(path,pairs):
    p=fg/path
    s=p.read_text(encoding='utf-8')
    for old,new in pairs:
        if s.count(old)!=1:
            raise RuntimeError(f'Parallel patch {path}: expected one {old[:120]!r}, found {s.count(old)}')
        s=s.replace(old,new,1)
    p.write_text(s,encoding='utf-8',newline='\n')

# One generated output allocation and one pending computation, never a queue
# of future frames. Vulkan still has one in-flight submission. CUDA source
# retirement includes both generation and luma readers. A stale computation
# may finish, but never blocks a fresh real-frame submission or gets presented.
edit('src/cuda_pipeline.h',[
 ('CUevent ready{},lastDisplayRead{},directRelease{},lumaReady{};',
  'CUevent ready{},lastDisplayRead{},directRelease{},lumaReady{},lastGeneratedRead{};'),
 ('CUstream displayStream{},flowInputStream{},flowOutputStream{};',
  '''CUstream displayStream{},flowInputStream{},flowOutputStream{},lumaStream{},generationStream{};
    CUevent generationReady{};
    uint64_t generatedReturnValue{},preparedSequence{};
    float preparedHorizon{},preparedRadius{},preparedFeather{};
    bool generationPending=false;'''),
 ('        cu.check(cu.createStream(&flowInputStream,CU_STREAM_NON_BLOCKING),"Create NvOFA input stream");',
  '''        cu.check(cu.createStream(&lumaStream,CU_STREAM_NON_BLOCKING),"Create independent luma stream");
        cu.check(cu.createPriorityStream(&generationStream,CU_STREAM_NON_BLOCKING,leastPriority),"Create independent generated-frame stream");
        generationReady=cu.event();
        cu.check(cu.createStream(&flowInputStream,CU_STREAM_NON_BLOCKING),"Create NvOFA input stream");'''),
 ('state.directRelease=cu.event();state.lumaReady=cu.event();',
  'state.directRelease=cu.event();state.lumaReady=cu.event();state.lastGeneratedRead=cu.event();'),
 ('        cu.launch(stageKernel,displayStream,width,height,args);\n        cu.check(cu.recordEvent(state.lumaReady,displayStream),"Publish native pre-staged luma");',
  '''        cu.check(cu.waitEvent(lumaStream,frame.captured,0),"Order independent luma after capture");
        cu.check(cu.waitEvent(lumaStream,state.directRelease,0),"Order luma after previous raw ownership");
        cu.launch(stageKernel,lumaStream,width,height,args);
        cu.check(cu.recordEvent(state.lumaReady,lumaStream),"Publish independent native luma");'''),
 ('cu.check(result,"Import Vulkan timeline into CUDA");',
  'cu.check(result,"Import Vulkan timeline into CUDA");generatedReturnValue=dx.vk.interopValue;generationPending=false;'),
 ('    void ReleaseOutputs() {',
  '''    void PrepareReal(int current){
        PrestageNative(current);
    }
    bool PrepareGenerated(VkDevices& dx,int current,int previous,float horizon,float radius,float feather){
        if(!(horizon>0.f))return false;
        const auto seq=capture.frames[current].sequence;
        if(generationPending){
            // Never queue another generation behind an unfinished one.
            if(!cu.complete(generationReady))return false;
            if(preparedSequence==seq&&std::abs(preparedHorizon-horizon)<=.12f&&
               preparedRadius==radius&&preparedFeather==feather)return true;
            generationPending=false;
        }
        auto& state=states[current];
        // A real submission can still own its raw color input. Wait only
        // on those source allocations, not all Vulkan/display work.
        for(int slot:{previous,current}){
            cu.check(cu.waitEvent(generationStream,capture.frames[slot].captured,0),"Order generation after capture");
            cu.check(cu.waitEvent(generationStream,states[slot].directRelease,0),"Order generation after raw ownership");
        }
        cu.check(cu.waitEvent(generationStream,state.ready,0),"Order generation after NvOFA");
        CUDA_EXTERNAL_SEMAPHORE_WAIT_PARAMS returned{};returned.params.fence.value=generatedReturnValue;
        cu.check(cu.waitSemaphore(&interopSemaphore,&returned,1,generationStream),"Wait only for generated output ownership");
        SourcePair images=pair(current,previous,true);
        CUdeviceptr cut=state.sceneCut;
        OutputImage target{outputPixels,images.width,images.height};
        if(dx.vk.sourceExtent.width!=target.width||dx.vk.sourceExtent.height!=target.height)
            throw Error("Parallel native output dimensions disagree");
        void* args[]={&images,&target,&horizon,&radius,&feather,&cut};
        cu.launch(renderKernel,generationStream,target.width,target.height,args);
        cu.check(cu.recordEvent(generationReady,generationStream),"Publish independently generated frame");
        preparedSequence=seq;preparedHorizon=horizon;preparedRadius=radius;preparedFeather=feather;
        generationPending=true;
        return false; // renderer must recheck latest capture before acquiring a swapchain image
    }
    void ReleaseOutputs() {
        if(lumaStream)cu.check(cu.syncStream(lumaStream),"Drain independent luma before resize");
        if(generationStream)cu.check(cu.syncStream(generationStream),"Drain independent generation before resize");'''),
 ('        cu.check(cu.recordEvent(state.lastDisplayRead,displayStream),"Fence displayed capture");',
  '''        cu.check(cu.recordEvent(state.lastDisplayRead,displayStream),"Fence displayed capture");
        cu.check(cu.recordEvent(state.lastGeneratedRead,generationStream),"Fence independently generated capture reads");'''),
 ('        return cu.complete(state.lastDisplayRead);',
  '        return cu.complete(state.lastDisplayRead)&&cu.complete(state.lastGeneratedRead)&&cu.complete(state.lumaReady);'),
 ('        if(direct&&stageForFlow)PrestageNative(current);\n        if(!direct)cu.launch(renderKernel,displayStream,target.width,target.height,args);',
  '''        if(direct){
            if(stageForFlow)PrestageNative(current);
            // Even if the user toggled FG Off since early preparation, the
            // raw color ownership handoff must follow the luma reader.
            if(state.stagedSequence==capture.frames[current].sequence)
                cu.check(cu.waitEvent(displayStream,state.lumaReady,0),"Order Vulkan raw ownership after luma");
        }
        if(!direct){
            if(!generationPending||preparedSequence!=capture.frames[current].sequence||!cu.complete(generationReady))
                throw Error("Generated submission without matching completed preparation");
            cu.check(cu.waitEvent(displayStream,generationReady,0),"Publish generated output to Vulkan");
        }'''),
 ('        if(direct){\n            // Vulkan signals only after releasing ownership of the actual',
  '''        if(!direct){
            // Track the return value for the generated allocation separately
            // from intervening real-frame handoffs on the shared timeline.
            generatedReturnValue=dx.vk.interopValue;generationPending=false;
        }
        if(direct){
            // Vulkan signals only after releasing ownership of the actual'''),
 ('        if (flowInputStream) cu.syncStream(flowInputStream);',
  '''        if(lumaStream)cu.syncStream(lumaStream);
        if(generationStream)cu.syncStream(generationStream);
        if (flowInputStream) cu.syncStream(flowInputStream);'''),
 ('if(state.lumaReady)cu.destroyEvent(state.lumaReady);',
  'if(state.lumaReady)cu.destroyEvent(state.lumaReady);\n            if(state.lastGeneratedRead)cu.destroyEvent(state.lastGeneratedRead);'),
 ('        if (displayStream) cu.destroyStream(displayStream);',
  '''        if(generationReady)cu.destroyEvent(generationReady);
        if(lumaStream)cu.destroyStream(lumaStream);
        if(generationStream)cu.destroyStream(generationStream);
        if (displayStream) cu.destroyStream(displayStream);'''),
])
edit('src/main.cpp',[
 ('                const bool flowReady=useFlow && flow.Ready(current,sequence);',
  '''                const bool flowReady=useFlow && flow.Ready(current,sequence);
                if(realFramePending&&useFlow&&!flow.UsesSlot(current))gpu.PrepareReal(current);'''),
 ('                const bool doPresent=realFramePending||next>=0||sincePresent>=step;',
  '''                // Prepare at most one fake near its deadline on a separate
                // stream. This work never acquires a swapchain image.
                const float radius=float(g_centerRadiusPx.load(std::memory_order_relaxed));
                const float feather=float(g_centerFeatherPx.load(std::memory_order_relaxed));
                const float dueHorizon=float(std::clamp((elapsed+std::max(0.0,step-sincePresent))/sourcePeriod,0.0,1.25));
                bool generatedReady=false;
                if(!realFramePending&&factor>1&&flowReady&&sincePresent+.0005>=step)
                    generatedReady=gpu.PrepareGenerated(dx,current,previous,dueHorizon,radius,feather);
                const bool doPresent=realFramePending||next>=0||sincePresent>=step;'''),
 ('                    if(realFramePending&&flow.UsesSlot(current)){SwitchToThread();continue;}',
  '''                    if(realFramePending&&flow.UsesSlot(current)){SwitchToThread();continue;}
                    if(!realFramePending){
                        if(!generatedReady){SwitchToThread();continue;}
                        // If a newer capture arrived while the fake was
                        // preparing, let the next loop consume it first.
                        std::lock_guard<std::mutex> l(mailbox.mutex);
                        if(mailbox.ready>=0)continue;
                    }'''),
 ('                    const float prediction=(realFramePending||factor<=1||!flowReady)?0.f:\n                        float(std::clamp(elapsed/sourcePeriod,0.0,1.25));',
  '                    const float prediction=realFramePending?0.f:dueHorizon;'),
 ('float(g_centerRadiusPx.load(std::memory_order_relaxed)),\n                             float(g_centerFeatherPx.load(std::memory_order_relaxed)));',
  'radius,feather);'),
])
with (fg/'README.md').open('a',encoding='utf-8') as f:
    f.write('\n## Parallel preparation experiment\nNative luma staging has its own nonblocking CUDA stream, launched before Vulkan acquire when flow is useful. Its per-slot event is still mandatory before transferring color ownership. Generated frames are prepared on a separate lower-priority CUDA stream, with one pending result and an independent record of the last generated-output return value on the shared timeline. A completed result is eligible only for the same source sequence, bounded prediction horizon and unchanged protection settings. Real captures are prioritized over unsubmitted generated results; the renderer rechecks the capture mailbox before fake acquire. Source retirement tracks generated, luma, flow and display reads. No extra full-color copy, no changes to NGX real-only evaluation, UI, native color and resolution or fallback policy. Single Vulkan in-flight slot and final NGX blit retained intentionally; already submitted GPU work is not preemptible. GPU execution overlap, pacing, visual quality and latency require target testing.\n')
print('Independent luma and bounded asynchronous generated-frame preparation applied.')
