# Parallel V4: slot-local ownership return and fractional dynamic deadlines.
from pathlib import Path
root=Path(__file__).resolve().parent
fg=root/'fg'
def edit(path,pairs):
    p=fg/path
    s=p.read_text(encoding='utf-8')
    for a,b in pairs:
        if s.count(a)!=1: raise RuntimeError(f'Parallel V4 {path}: {a[:120]!r} count={s.count(a)}')
        s=s.replace(a,b,1)
    p.write_text(s,encoding='utf-8',newline='\n')

# Each real capture allocation receives its own timeline. All signals on
# each timeline alternate CUDA->Vulkan and Vulkan->CUDA. The capture pool
# remains strictly exclusive; no simultaneous cross-API raw-color reads.
edit('src/vulkan_presenter.h',[
 ('struct SharedCapture {VkBuffer buffer{};VkDeviceMemory memory{};VkDeviceSize bytes{},allocation{};};',
  'struct SharedCapture {VkBuffer buffer{};VkDeviceMemory memory{};VkDeviceSize bytes{},allocation{};VkSemaphore timeline{};uint64_t value{};};'),
 ('        c.bytes=bytes;',
  '''        c.bytes=bytes;
        VkSemaphoreTypeCreateInfo slotType{VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO};
        slotType.semaphoreType=VK_SEMAPHORE_TYPE_TIMELINE;slotType.initialValue=0;
        VkExportSemaphoreCreateInfo slotExport{VK_STRUCTURE_TYPE_EXPORT_SEMAPHORE_CREATE_INFO};
        slotExport.handleTypes=VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_WIN32_BIT;slotExport.pNext=&slotType;
        VkSemaphoreCreateInfo slotCreate{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};slotCreate.pNext=&slotExport;
        V(vkCreateSemaphore(device,&slotCreate,nullptr,&c.timeline),"Create per-capture ownership timeline");'''),
 ('    HANDLE ExportCapture(unsigned slot){',
  '''    HANDLE ExportCaptureTimeline(unsigned slot){
        VkSemaphoreGetWin32HandleInfoKHR info{VK_STRUCTURE_TYPE_SEMAPHORE_GET_WIN32_HANDLE_INFO_KHR};
        info.semaphore=sharedCapture.at(slot).timeline;info.handleType=VK_EXTERNAL_SEMAPHORE_HANDLE_TYPE_OPAQUE_WIN32_BIT;
        HANDLE h{};
        V(Proc<PFN_vkGetSemaphoreWin32HandleKHR>("vkGetSemaphoreWin32HandleKHR")(device,&info,&h),"Export per-capture timeline");return h;
    }
    HANDLE ExportCapture(unsigned slot){'''),
 ('const VkSemaphore selectedTimeline=direct?interopTimeline:generatedTimeline;',
  'const VkSemaphore selectedTimeline=direct?sharedCapture.at(unsigned(captureSlot)).timeline:generatedTimeline;'),
 ('if(direct)interopValue=outValue;else generatedValue=outValue;',
  'if(direct)sharedCapture.at(unsigned(captureSlot)).value=outValue;else generatedValue=outValue;'),
 ('if(!interopTimeline){','if(!generatedTimeline){'),
 ('V(vkCreateSemaphore(device,&sc,nullptr,&interopTimeline),"Create CUDA/Vulkan real timeline");',
  '/* Real timelines are allocated per capture slot. */'),
 ('for(auto& c:sharedCapture){if(c.buffer)vkDestroyBuffer(device,c.buffer,nullptr);if(c.memory)vkFreeMemory(device,c.memory,nullptr);}',
  'for(auto& c:sharedCapture){if(c.timeline)vkDestroySemaphore(device,c.timeline,nullptr);if(c.buffer)vkDestroyBuffer(device,c.buffer,nullptr);if(c.memory)vkFreeMemory(device,c.memory,nullptr);}'),
])
edit('src/cuda_pipeline.h',[
 ('std::array<CUexternalMemory,kNumCapture> captureMemory{};',
  '''std::array<CUexternalMemory,kNumCapture> captureMemory{};
    std::array<CUexternalSemaphore,kNumCapture> captureTimelines{};
    std::array<CUstream,kNumCapture> captureReturns{};'''),
 ('            dx.vk.CreateSharedCapture(i,capture.CaptureCapacity());',
  '''            dx.vk.CreateSharedCapture(i,capture.CaptureCapacity());
            CUDA_EXTERNAL_SEMAPHORE_HANDLE_DESC slotDesc{};slotDesc.type=CU_EXTERNAL_SEMAPHORE_HANDLE_TYPE_TIMELINE_SEMAPHORE_WIN32;
            slotDesc.handle.win32.handle=dx.vk.ExportCaptureTimeline(i);
            auto slotStatus=cu.importSemaphore(&captureTimelines[i],&slotDesc);CloseHandle(slotDesc.handle.win32.handle);
            cu.check(slotStatus,"Import per-capture ownership timeline");
            cu.check(cu.createStream(&captureReturns[i],CU_STREAM_NON_BLOCKING),"Create per-capture ownership return stream");'''),
 ('sd.handle.win32.handle=dx.vk.ExportTimeline();result=cu.importSemaphore(&interopSemaphore,&sd);CloseHandle(sd.handle.win32.handle);cu.check(result,"Import Vulkan timeline into CUDA");',
  '/* Real-frame timelines were imported during capture allocation. */'),
 ('auto* outputSemaphore=directOutput?&interopSemaphore:&generatedSemaphore;',
  'auto* outputSemaphore=directOutput?&captureTimelines.at(current):&generatedSemaphore;'),
 ('const auto outputValue=directOutput?dx.vk.interopValue:dx.vk.generatedValue;',
  'const auto outputValue=directOutput?dx.vk.sharedCapture.at(current).value:dx.vk.generatedValue;'),
 ('CUDA_EXTERNAL_SEMAPHORE_WAIT_PARAMS returned{};returned.params.fence.value=dx.vk.interopValue;\n            cu.check(cu.waitSemaphore(&interopSemaphore,&returned,1,displayStream),"Return native capture ownership to CUDA");\n            cu.check(cu.recordEvent(state.directRelease,displayStream),"Publish returned native capture ownership");',
  '''CUDA_EXTERNAL_SEMAPHORE_WAIT_PARAMS returned{};returned.params.fence.value=dx.vk.sharedCapture.at(current).value;
            const auto returnStream=captureReturns.at(current);
            cu.check(cu.waitSemaphore(&captureTimelines.at(current),&returned,1,returnStream),"Return only this capture slot to CUDA");
            cu.check(cu.recordEvent(state.directRelease,returnStream),"Publish returned native capture ownership");'''),
 ('return cu.complete(state.lastDisplayRead)&&cu.complete(state.lastGeneratedRead)&&cu.complete(state.lumaReady);',
  'return cu.complete(state.lastDisplayRead)&&cu.complete(state.lastGeneratedRead)&&cu.complete(state.lumaReady)&&cu.complete(state.directRelease);'),
 ('        if(lumaStream)cu.syncStream(lumaStream);',
  '''        for(auto stream:captureReturns)if(stream)cu.syncStream(stream);
        if(lumaStream)cu.syncStream(lumaStream);'''),
 ('            if(captureMemory[i])cu.destroyMemory(captureMemory[i]);',
  '''            if(captureMemory[i])cu.destroyMemory(captureMemory[i]);
            if(captureReturns[i])cu.destroyStream(captureReturns[i]);
            if(captureTimelines[i])cu.destroySemaphore(captureTimelines[i]);'''),
 # If a real is due soon, reuse completed work but don't launch more work.
 ('bool PrepareGenerated(VkDevices& dx,int current,int previous,float horizon,float radius,float feather){',
  'bool PrepareGenerated(VkDevices& dx,int current,int previous,float horizon,float radius,float feather,bool allowLaunch){'),
 ('        auto& state=states[current];\n        // A real submission',
  '        if(!allowLaunch)return false;\n        auto& state=states[current];\n        // A real submission'),
])

# Dynamic scheduling uses an absolute host-clock phase, rather than rounding
# source FPS to a fixed integer multiplier or accumulating present-call delay.
# Every submitted real frame consumes a scheduled slot; it never waits for
# that slot. Missed slots are dropped, never replayed in a burst.
edit('src/main.cpp',[
 ('        int stableDynamicFactor=1, proposedDynamicFactor=1, proposalSamples=0;',
  '''        double dynamicDeadline=0.;
        int deadlineTarget=0,deadlineMode=-1;
        unsigned generatedSinceReal=0;'''),
 ('                previousPresent={};',
  '                previousPresent={};dynamicDeadline=0.;generatedSinceReal=0;'),
 ('''                const int measuredFactor=std::clamp(int(std::round(double(target)*sourcePeriod)),1,6);
                if(mode==0 && next>=0){
                    if(measuredFactor!=stableDynamicFactor){
                        if(measuredFactor==proposedDynamicFactor)++proposalSamples;
                        else {proposedDynamicFactor=measuredFactor;proposalSamples=1;}
                        if(proposalSamples>=3){stableDynamicFactor=measuredFactor;proposalSamples=0;}
                    }else proposalSamples=0;
                }
                const int factor=(mode==0)?stableDynamicFactor:mode;''',
  '''                const int factor=(mode==0)?std::clamp(int(std::ceil(double(target)*sourcePeriod)),1,6):mode;
                const double nowSeconds=double(now.QuadPart)/double(freq.QuadPart);
                if(deadlineTarget!=target||deadlineMode!=mode){
                    deadlineTarget=target;deadlineMode=mode;dynamicDeadline=0.;
                }'''),
 ('''                const double step=(mode==0)
                    ?std::max(sourcePeriod/double(factor),1.0/double(target))
                    :sourcePeriod/double(factor);''',
  '''                const double step=(mode==0)
                    ?std::max(sourcePeriod/6.0,1.0/double(target))
                    :sourcePeriod/double(factor);
                if(mode==0&&(dynamicDeadline<=0.||nowSeconds-dynamicDeadline>step*3.))
                    dynamicDeadline=nowSeconds;
                const double timeToPresent=mode==0?dynamicDeadline-nowSeconds:step-sincePresent;'''),
 ('(elapsed+std::max(0.0,step-sincePresent))/sourcePeriod',
  '(elapsed+std::max(0.0,timeToPresent))/sourcePeriod'),
 ('''                if(!realFramePending&&factor>1&&flowReady&&!realDueSoon&&sincePresent+lead>=step)
                    generatedReady=gpu.PrepareGenerated(dx,current,previous,dueHorizon,radius,feather);
                const bool doPresent=realFramePending||next>=0||sincePresent>=step;''',
  '''                if(!realFramePending&&factor>1&&flowReady&&(mode!=0||generatedSinceReal<5)&&timeToPresent<=lead)
                    generatedReady=gpu.PrepareGenerated(dx,current,previous,dueHorizon,radius,feather,!realDueSoon);
                const bool doPresent=realFramePending||next>=0||timeToPresent<=0.;'''),
 ('''                    overlay.SetVisible(true);
                    realFramePending=false;''',
  '''                    // Draw has already enqueued the slot-local return event.
                    // Cached luma can now feed NvOFA while the graphics work
                    // is still in flight; the scene gate waits for raw ownership.
                    if(realFramePending){
                        generatedSinceReal=0;
                        if(useFlow)flow.Request(current,previous,sequence);
                    }else ++generatedSinceReal;
                    overlay.SetVisible(true);
                    realFramePending=false;'''),
 ('                    QueryPerformanceCounter(&previousPresent);',
  '''                    QueryPerformanceCounter(&previousPresent);
                    if(mode==0){
                        const double submitted=double(previousPresent.QuadPart)/double(freq.QuadPart);
                        // Count this frame against the next phase slot. If
                        // submission was late, skip expired slots in O(1).
                        dynamicDeadline+=step;
                        if(dynamicDeadline<=submitted)
                            dynamicDeadline+=(std::floor((submitted-dynamicDeadline)/step)+1.)*step;
                    }'''),
])
with (fg/'README.md').open('a',encoding='utf-8') as f:
    f.write('\n## Parallel V4\nPer-capture exported timeline and CUDA return stream remove the shared real-return stream dependency; retirement explicitly checks the slot return event. Flow is requested immediately after Draw has enqueued the return event (not before raw ownership is published). Cached luma may overlap outstanding graphics; raw scene gate still waits. Dynamic uses absolute host-clock deadlines, target interval bounded by x6, skips missed slots and counts every urgent real frame toward the phase, with at most five generated frames between real submissions. Manual pacing retained. Ready generated work may be reused near expected capture, but new speculative launches are suppressed. No image math or NGX changes. Retains one Vulkan submission in flight and one generated output; no claims of exact displayed 320 Hz or GPU preemption. Windows compilation, offline GPU validation and A/B latency measurements required.\n')
print('Parallel V4 per-slot ownership and fractional deadline scheduler applied.')
