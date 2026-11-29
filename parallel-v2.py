# Parallel V2: isolate generated output timeline, prebind descriptors, adapt lead.
from pathlib import Path
root=Path(__file__).resolve().parent
fg=root/'fg'
def edit(path,pairs):
    p=fg/path
    s=p.read_text(encoding='utf-8')
    for a,b in pairs:
        if s.count(a)!=1: raise RuntimeError(f'Parallel V2 {path}: {a[:110]!r} count={s.count(a)}')
        s=s.replace(a,b,1)
    p.write_text(s,encoding='utf-8',newline='\n')

edit('src/vulkan_presenter.h',[
 ('VkDescriptorSetLayout setLayout{}; VkDescriptorPool pool{}; VkDescriptorSet set{};',
  'VkDescriptorSetLayout setLayout{}; VkDescriptorPool pool{}; VkDescriptorSet set{};\n    std::array<VkDescriptorSet,kNumCapture> captureSets{};'),
 ('VkSemaphore acquired{}, sleepTimeline{}, interopTimeline{};',
  'VkSemaphore acquired{}, sleepTimeline{}, interopTimeline{},generatedTimeline{};'),
 ('uint64_t interopValue{}; VkFence finished{};',
  'uint64_t interopValue{},generatedValue{}; VkFence finished{};'),
 ('VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1};VkDescriptorPoolCreateInfo dp{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};dp.maxSets=1;',
  'VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1+kNumCapture};VkDescriptorPoolCreateInfo dp{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};dp.maxSets=1+kNumCapture;'),
 ('V(vkAllocateDescriptorSets(device,&da,&set),"Descriptor set");',
  '''V(vkAllocateDescriptorSets(device,&da,&set),"Descriptor set");
        for(auto& captureSet:captureSets)
            V(vkAllocateDescriptorSets(device,&da,&captureSet),"Persistent capture descriptor set");'''),
 ('V(vkBindBufferMemory(device,c.buffer,c.memory,0),"Bind native shared capture");',
  '''V(vkBindBufferMemory(device,c.buffer,c.memory,0),"Bind native shared capture");
        VkDescriptorBufferInfo captureInfo{c.buffer,0,c.bytes};
        VkWriteDescriptorSet captureWrite{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        captureWrite.dstSet=captureSets.at(slot);captureWrite.descriptorCount=1;
        captureWrite.descriptorType=VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;captureWrite.pBufferInfo=&captureInfo;
        vkUpdateDescriptorSets(device,1,&captureWrite,0,nullptr);'''),
 ('V(vkCreateSemaphore(device,&sc,nullptr,&interopTimeline),"Create CUDA/Vulkan timeline");',
  '''V(vkCreateSemaphore(device,&sc,nullptr,&interopTimeline),"Create CUDA/Vulkan real timeline");
            V(vkCreateSemaphore(device,&sc,nullptr,&generatedTimeline),"Create CUDA/Vulkan generated timeline");'''),
 ('HANDLE ExportTimeline(){VkSemaphoreGetWin32HandleInfoKHR info{VK_STRUCTURE_TYPE_SEMAPHORE_GET_WIN32_HANDLE_INFO_KHR};info.semaphore=interopTimeline;',
  'HANDLE ExportTimeline(bool generated=false){VkSemaphoreGetWin32HandleInfoKHR info{VK_STRUCTURE_TYPE_SEMAPHORE_GET_WIN32_HANDLE_INFO_KHR};info.semaphore=generated?generatedTimeline:interopTimeline;'),
 ('        BindReadBuffer(selected,bytes);',
  '''        const VkDescriptorSet selectedSet=direct?captureSets.at(unsigned(captureSlot)):set;
        const VkSemaphore selectedTimeline=direct?interopTimeline:generatedTimeline;'''),
 ('vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_GRAPHICS,layout,0,1,&set,0,nullptr);',
  'vkCmdBindDescriptorSets(cmd,VK_PIPELINE_BIND_POINT_GRAPHICS,layout,0,1,&selectedSet,0,nullptr);'),
 ('VkSemaphore waits[]={acquired,interopTimeline}, signals[]={rendered[ix],interopTimeline};',
  'VkSemaphore waits[]={acquired,selectedTimeline}, signals[]={rendered[ix],selectedTimeline};'),
 ('interopValue=outValue;',
  'if(direct)interopValue=outValue;else generatedValue=outValue;'),
 ('if(interopTimeline)vkDestroySemaphore(device,interopTimeline,nullptr);',
  'if(generatedTimeline)vkDestroySemaphore(device,generatedTimeline,nullptr);if(interopTimeline)vkDestroySemaphore(device,interopTimeline,nullptr);'),
])
edit('src/cuda_pipeline.h',[
 ('CUexternalSemaphore interopSemaphore{};',
  'CUexternalSemaphore interopSemaphore{},generatedSemaphore{};'),
 ('if(interopSemaphore)cu.destroySemaphore(interopSemaphore);interopSemaphore=nullptr;',
  'if(generatedSemaphore)cu.destroySemaphore(generatedSemaphore);generatedSemaphore=nullptr;\n        if(interopSemaphore)cu.destroySemaphore(interopSemaphore);interopSemaphore=nullptr;'),
 ('cu.check(result,"Import Vulkan timeline into CUDA");generatedReturnValue=dx.vk.interopValue;generationPending=false;',
  '''cu.check(result,"Import Vulkan timeline into CUDA");
        sd.handle.win32.handle=dx.vk.ExportTimeline(true);
        result=cu.importSemaphore(&generatedSemaphore,&sd);CloseHandle(sd.handle.win32.handle);
        cu.check(result,"Import independent generated output timeline");
        generatedReturnValue=dx.vk.generatedValue;generationPending=false;'''),
 ('cu.waitSemaphore(&interopSemaphore,&returned,1,generationStream)',
  'cu.waitSemaphore(&generatedSemaphore,&returned,1,generationStream)'),
 ('generatedReturnValue=dx.vk.interopValue;generationPending=false;',
  'generatedReturnValue=dx.vk.generatedValue;generationPending=false;'),
 ('CUDA_EXTERNAL_SEMAPHORE_WAIT_PARAMS wait{};wait.params.fence.value=dx.vk.interopValue;',
  '''const bool directOutput=kind==FrameKind::Real;
        auto* outputSemaphore=directOutput?&interopSemaphore:&generatedSemaphore;
        const auto outputValue=directOutput?dx.vk.interopValue:dx.vk.generatedValue;
        CUDA_EXTERNAL_SEMAPHORE_WAIT_PARAMS wait{};wait.params.fence.value=outputValue;'''),
 ('cu.waitSemaphore(&interopSemaphore,&wait,1,displayStream)',
  'cu.waitSemaphore(outputSemaphore,&wait,1,displayStream)'),
 ('signal.params.fence.value=dx.vk.interopValue+1;',
  'signal.params.fence.value=outputValue+1;'),
 ('cu.signalSemaphore(&interopSemaphore,&signal,1,displayStream)',
  'cu.signalSemaphore(outputSemaphore,&signal,1,displayStream)'),
 ('    bool generationPending=false;',
  '''    bool generationPending=false;
    LARGE_INTEGER generationStarted{},generationClock{};
    bool generationTimingPending=false;
    double generationLead=.0005; // seconds, render-thread only
    void UpdateGenerationTiming(){
        if(!generationTimingPending||!generationClock.QuadPart||!cu.complete(generationReady))return;
        LARGE_INTEGER q{};QueryPerformanceCounter(&q);
        const double measured=double(q.QuadPart-generationStarted.QuadPart)/double(generationClock.QuadPart);
        // Includes GPU wait and host observation latency. Bounded EWMA:
        // no artificial GPU sync and no unbounded speculative queue.
        if(measured>0.0&&measured<.02)
            generationLead=std::clamp(.85*generationLead+.15*(measured+.00015),.0002,.002);
        generationTimingPending=false;
    }
public:
    double GenerationLead(double step){
        UpdateGenerationTiming();
        return std::min(generationLead,step*.65);
    }
private:'''),
 ('        if(!(horizon>0.f))return false;',
  '        UpdateGenerationTiming();\n        if(!(horizon>0.f))return false;'),
 ('        cu.launch(renderKernel,generationStream,target.width,target.height,args);',
  '''        if(!generationClock.QuadPart)QueryPerformanceFrequency(&generationClock);
        QueryPerformanceCounter(&generationStarted);generationTimingPending=true;
        cu.launch(renderKernel,generationStream,target.width,target.height,args);'''),
])
edit('src/main.cpp',[
 ('                if(!realFramePending&&factor>1&&flowReady&&sincePresent+.0005>=step)',
  '''                const double lead=gpu.GenerationLead(step);
                // Do not start more speculative work near the predicted
                // next real capture. A real frame always wins if available.
                const bool realDueSoon=elapsed<sourcePeriod&&sourcePeriod-elapsed<lead;
                if(!realFramePending&&factor>1&&flowReady&&!realDueSoon&&sincePresent+lead>=step)'''),
])
with (fg/'README.md').open('a',encoding='utf-8') as f:
    f.write('\n## Parallel V2\nThe real capture and generated output handoffs now use independent exported Vulkan timeline semaphores, each with its own CUDA import and counter. Capture descriptor sets are allocated once and bound during shared capture creation; generated output retains its existing persistent descriptor. No per-present descriptor rewrites. Adaptive generated preparation lead measures observed completion without blocking (including scheduling/observation delay, not pure kernel time), clamps its EWMA to 0.2–2 ms and 65% of the frame interval, and avoids starting a fake close to an expected real capture. The original one-in-flight graphics submission, strict source ownership, native color/extent, extrapolation and NGX paths remain. Real and fake GPU execution still share the graphics queue; no guarantee of preemption or independent flip. Runtime profiling required.\n')
print('Parallel V2 isolated timelines, prebound descriptors and adaptive preparation applied.')
