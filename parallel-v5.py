# Parallel V5: two independent generated GPU allocations, one pending result.
from pathlib import Path
root=Path(__file__).resolve().parent
fg=root/'fg'
def edit(path,pairs):
    p=fg/path
    s=p.read_text(encoding='utf-8')
    for a,b in pairs:
        if s.count(a)!=1: raise RuntimeError(f'Parallel V5 {path}: {a[:120]!r} count={s.count(a)}')
        s=s.replace(a,b,1)
    p.write_text(s,encoding='utf-8',newline='\n')

# Both output buffers have a distinct descriptor, exported timeline and
# cached draw commands. Existing native targets are initialized only once.
# The single graphics fence remains the admission guard; this is overlap,
# not extra queued Presents.
edit('src/vulkan_presenter.h',[
 ('VkBuffer output{}; VkDeviceMemory outputMemory{}; VkDeviceSize outputBytes{}, allocationBytes{};',
  '''VkBuffer output{},secondOutput{};
    VkDeviceMemory outputMemory{},secondOutputMemory{};
    VkDeviceSize outputBytes{},allocationBytes{},secondAllocationBytes{};
    VkDescriptorSet secondSet{};
    VkSemaphore secondTimeline{};
    uint64_t secondGeneratedValue{};'''),
 ('VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,1+kNumCapture};VkDescriptorPoolCreateInfo dp{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};dp.maxSets=1+kNumCapture;',
  'VkDescriptorPoolSize size{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,2+kNumCapture};VkDescriptorPoolCreateInfo dp{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};dp.maxSets=2+kNumCapture;'),
 ('V(vkAllocateDescriptorSets(device,&da,&set),"Descriptor set");',
  '''V(vkAllocateDescriptorSets(device,&da,&set),"Descriptor set");
        V(vkAllocateDescriptorSets(device,&da,&secondSet),"Second generated descriptor set");'''),
 ('const size_t slots=size_t(kNumCapture)+1;',
  'const size_t slots=size_t(kNumCapture)+2;'),
 ('size_t(ix)*slots+size_t(captureSlot+1)',
  'size_t(ix)*slots+size_t(captureSlot+2)'),
 ('        outputBytes=VkDeviceSize(width)*height*4;',
  '''        outputBytes=VkDeviceSize(width)*height*4;
        CreateGeneratedSlot(output,outputMemory,allocationBytes,set,generatedTimeline);
        CreateGeneratedSlot(secondOutput,secondOutputMemory,secondAllocationBytes,secondSet,secondTimeline);
        PreallocateDraws();
    }
    void PreallocateDraws(){
        // Allocate command buffers before the first hot-path use. Recording
        // still waits for the real capture pitch; no guessed pitch.
        for(uint32_t ix=0;ix<images.size();++ix)
            for(int slot=-2;slot<int(kNumCapture);++slot)
                (void)CachedFor(ix,slot);
    }
    void CreateGeneratedSlot(VkBuffer& output,VkDeviceMemory& outputMemory,
                             VkDeviceSize& allocationBytes,VkDescriptorSet set,
                             VkSemaphore& generatedTimeline){'''),
 ('V(vkBeginCommandBuffer(cmd,&begin),"Begin initial ownership command");Barrier(false);',
  'V(vkBeginCommandBuffer(cmd,&begin),"Begin initial ownership command");Barrier(false,output);'),
 ('HANDLE ExportMemory(){VkMemoryGetWin32HandleInfoKHR info{VK_STRUCTURE_TYPE_MEMORY_GET_WIN32_HANDLE_INFO_KHR};info.memory=outputMemory;',
  'HANDLE ExportMemory(bool second=false){VkMemoryGetWin32HandleInfoKHR info{VK_STRUCTURE_TYPE_MEMORY_GET_WIN32_HANDLE_INFO_KHR};info.memory=second?secondOutputMemory:outputMemory;'),
 ('HANDLE ExportTimeline(bool generated=false){VkSemaphoreGetWin32HandleInfoKHR info{VK_STRUCTURE_TYPE_SEMAPHORE_GET_WIN32_HANDLE_INFO_KHR};info.semaphore=generated?generatedTimeline:interopTimeline;',
  'HANDLE ExportTimeline(bool generated=false,bool second=false){VkSemaphoreGetWin32HandleInfoKHR info{VK_STRUCTURE_TYPE_SEMAPHORE_GET_WIN32_HANDLE_INFO_KHR};info.semaphore=generated?(second?secondTimeline:generatedTimeline):interopTimeline;'),
 ('void DropOutput(){ClearCachedDraws();',
  '''void DropOutput(){ClearCachedDraws();
        if(secondOutput)vkDestroyBuffer(device,secondOutput,nullptr);
        if(secondOutputMemory)vkFreeMemory(device,secondOutputMemory,nullptr);
        secondOutput={};secondOutputMemory={};secondAllocationBytes=0;'''),
 ('void Present(uint64_t inValue,FrameKind kind,int captureSlot=-1,uint32_t capturePitch=0){',
  'void Present(uint64_t inValue,FrameKind kind,int captureSlot=-1,uint32_t capturePitch=0,unsigned outputSlot=0){'),
 ('VkBuffer selected=direct?sharedCapture.at(unsigned(captureSlot)).buffer:output;',
  'VkBuffer selected=direct?sharedCapture.at(unsigned(captureSlot)).buffer:(outputSlot?secondOutput:output);'),
 ('const VkDescriptorSet selectedSet=direct?captureSets.at(unsigned(captureSlot)):set;',
  'const VkDescriptorSet selectedSet=direct?captureSets.at(unsigned(captureSlot)):(outputSlot?secondSet:set);'),
 ('const VkSemaphore selectedTimeline=direct?sharedCapture.at(unsigned(captureSlot)).timeline:generatedTimeline;',
  'const VkSemaphore selectedTimeline=direct?sharedCapture.at(unsigned(captureSlot)).timeline:(outputSlot?secondTimeline:generatedTimeline);'),
 ('CachedDraw* cached=warp?nullptr:&CachedFor(ix,captureSlot);',
  'CachedDraw* cached=warp?nullptr:&CachedFor(ix,direct?captureSlot:(outputSlot?-2:-1));'),
 ('if(direct)sharedCapture.at(unsigned(captureSlot)).value=outValue;else generatedValue=outValue;',
  'if(direct)sharedCapture.at(unsigned(captureSlot)).value=outValue;else if(outputSlot)secondGeneratedValue=outValue;else generatedValue=outValue;'),
 ('MakeSwap(w,h);if(warpEnabled&&output)MakeNativeTargets();',
  'MakeSwap(w,h);if(warpEnabled&&output)MakeNativeTargets();if(output)PreallocateDraws();'),
 ('if(generatedTimeline)vkDestroySemaphore(device,generatedTimeline,nullptr);',
  'if(secondTimeline)vkDestroySemaphore(device,secondTimeline,nullptr);if(generatedTimeline)vkDestroySemaphore(device,generatedTimeline,nullptr);'),
])

# Both output buffers are mapped directly into the existing CUDA context.
# Only one computation can be pending, including discarded work. After
# accepting a fake, switch to the other output. A stale fake is discarded
# in place and never submitted or allowed to accumulate a queue.
edit('src/cuda_pipeline.h',[
 ('    uint64_t generatedReturnValue{},preparedSequence{};',
  '''    uint64_t preparedSequence{};
    CUdeviceptr secondOutputPixels{};
    CUexternalMemory secondOutputMemory{};
    CUexternalSemaphore secondGeneratedSemaphore{};
    unsigned nextOutputSlot=0,preparedOutputSlot=0;'''),
 ('if(outputPixels)cu.freeMemory(outputPixels);outputPixels=0;',
  '''if(secondOutputPixels)cu.freeMemory(secondOutputPixels);secondOutputPixels=0;
        if(secondOutputMemory)cu.destroyMemory(secondOutputMemory);secondOutputMemory=nullptr;
        if(secondGeneratedSemaphore)cu.destroySemaphore(secondGeneratedSemaphore);secondGeneratedSemaphore=nullptr;
        if(outputPixels)cu.freeMemory(outputPixels);outputPixels=0;'''),
 ('cu.check(result,"Import independent generated output timeline");\n        generatedReturnValue=dx.vk.generatedValue;generationPending=false;',
  '''cu.check(result,"Import independent generated output timeline");
        md.handle.win32.handle=dx.vk.ExportMemory(true);md.size=dx.vk.secondAllocationBytes;
        result=cu.importMemory(&secondOutputMemory,&md);CloseHandle(md.handle.win32.handle);
        cu.check(result,"Import second generated Vulkan output");
        cu.check(cu.mapMemory(&secondOutputPixels,secondOutputMemory,&bd),"Map second native generated GPU buffer");
        sd.handle.win32.handle=dx.vk.ExportTimeline(true,true);
        result=cu.importSemaphore(&secondGeneratedSemaphore,&sd);CloseHandle(sd.handle.win32.handle);
        cu.check(result,"Import second independent generated timeline");
        nextOutputSlot=preparedOutputSlot=0;generationPending=false;'''),
 ('CUDA_EXTERNAL_SEMAPHORE_WAIT_PARAMS returned{};returned.params.fence.value=generatedReturnValue;\n        cu.check(cu.waitSemaphore(&generatedSemaphore,&returned,1,generationStream),"Wait only for generated output ownership");',
  '''preparedOutputSlot=nextOutputSlot;
        auto* selectedGeneratedSemaphore=preparedOutputSlot?&secondGeneratedSemaphore:&generatedSemaphore;
        CUDA_EXTERNAL_SEMAPHORE_WAIT_PARAMS returned{};
        returned.params.fence.value=preparedOutputSlot?dx.vk.secondGeneratedValue:dx.vk.generatedValue;
        cu.check(cu.waitSemaphore(selectedGeneratedSemaphore,&returned,1,generationStream),"Wait only for selected generated buffer ownership");'''),
 ('auto* outputSemaphore=directOutput?&captureTimelines.at(current):&generatedSemaphore;',
  'auto* outputSemaphore=directOutput?&captureTimelines.at(current):(preparedOutputSlot?&secondGeneratedSemaphore:&generatedSemaphore);'),
 ('const auto outputValue=directOutput?dx.vk.sharedCapture.at(current).value:dx.vk.generatedValue;',
  'const auto outputValue=directOutput?dx.vk.sharedCapture.at(current).value:(preparedOutputSlot?dx.vk.secondGeneratedValue:dx.vk.generatedValue);'),
 ('dx.vk.Present(signal.params.fence.value,kind,direct?current:-1,direct?images.currentPitch:0);',
  'dx.vk.Present(signal.params.fence.value,kind,direct?current:-1,direct?images.currentPitch:0,preparedOutputSlot);'),
])
# The V4 code uses the same textual reset on import and accepted present.
# The import edit is intentionally scoped by its preceding error string.
# Replace any remaining legacy return-value update after a fake submission.
p=fg/'src/cuda_pipeline.h'
s=p.read_text(encoding='utf-8')
a='generatedReturnValue=dx.vk.generatedValue;generationPending=false;'
if s.count(a)!=1: raise RuntimeError('V5 expected exactly one accepted-generated-frame reset')
s=s.replace(a,'nextOutputSlot=preparedOutputSlot^1u;generationPending=false;',1)
a='OutputImage target{outputPixels,images.width,images.height};'
if s.count(a)<1 or s.count(a)>2: raise RuntimeError('V5 unexpected generated output target count')
s=s.replace(a,'OutputImage target{preparedOutputSlot?secondOutputPixels:outputPixels,images.width,images.height};')
p.write_text(s,encoding='utf-8',newline='\n')

with (fg/'README.md').open('a',encoding='utf-8') as f:
    f.write('\n## Parallel V5\nTwo native-sized generated CUDA/Vulkan output allocations, distinct descriptors, timelines and reusable draw cache entries. One speculative generation remains the hard limit; alternate output only after accepting a generated Present. A stale result is overwritten only after its own completion event. Real capture allocation and slot timelines stay independent. Command handles preallocated after output setup and swap recreation; recording still uses measured pitch. Existing one-in-flight graphics admission, NGX real-only path and final blit, conservative input prediction, native NvOFA and source ownership remain. No extra output copy or extra queued Presents. Runtime testing required; reduced waiting is possible, not guaranteed, and the added buffer consumes VRAM.\n')
print('Parallel V5 dual generated buffers and preallocated draw handles applied.')
