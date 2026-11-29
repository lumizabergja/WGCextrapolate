# Parallel V3: bounded reusable Vulkan recording, separate raw input, GPU timing.
from pathlib import Path
root=Path(__file__).resolve().parent
fg=root/'fg'
def edit(path,pairs):
    p=fg/path
    s=p.read_text(encoding='utf-8')
    for a,b in pairs:
        if s.count(a)!=1: raise RuntimeError(f'Parallel V3 {path}: {a[:120]!r} count={s.count(a)}')
        s=s.replace(a,b,1)
    p.write_text(s,encoding='utf-8',newline='\n')

# Cache only the pure fullscreen draw. NGX must still record at the latest pose.
# The cache is keyed by source allocation and swap image, with pitch checked.
# Existing global fence guarantees that no cached command is pending on reuse.
edit('src/vulkan_presenter.h',[
 ('VkCommandPool commands{}; VkCommandBuffer cmd{};',
  '''VkCommandPool commands{}; VkCommandBuffer cmd{};
    struct CachedDraw { VkCommandBuffer command{}; uint32_t pitch{}; bool recorded=false; };
    std::vector<CachedDraw> cachedDraws;
    void ClearCachedDraws(){
        for(auto& entry:cachedDraws)if(entry.command)
            vkFreeCommandBuffers(device,commands,1,&entry.command);
        cachedDraws.clear();
    }
    CachedDraw& CachedFor(uint32_t ix,int captureSlot){
        const size_t slots=size_t(kNumCapture)+1;
        const size_t total=images.size()*slots;
        if(cachedDraws.empty())cachedDraws.resize(total);
        if(cachedDraws.size()!=total)throw Error("Stale Vulkan draw cache");
        auto& entry=cachedDraws.at(size_t(ix)*slots+size_t(captureSlot+1));
        if(!entry.command){
            VkCommandBufferAllocateInfo a{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
            a.commandPool=commands;a.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY;a.commandBufferCount=1;
            V(vkAllocateCommandBuffers(device,&a,&entry.command),"Allocate reusable fullscreen draw");
        }
        return entry;
    }'''),
 ('const bool warp=ShouldRecordNativeLatewarp(kind,warpEnabled);VkRenderPassBeginInfo rb',
  'VkRenderPassBeginInfo rb'),
 ('V(vkResetCommandBuffer(cmd,0),"Reset command buffer");VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};bi.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT;V(vkBeginCommandBuffer(cmd,&bi),"Begin command buffer");Barrier(true,selected);',
  '''const bool warp=ShouldRecordNativeLatewarp(kind,warpEnabled);
        const VkCommandBuffer originalCmd=cmd;
        CachedDraw* cached=warp?nullptr:&CachedFor(ix,captureSlot);
        if(cached)cmd=cached->command;
        const bool needsRecord=!cached||!cached->recorded||cached->pitch!=pitch;
        if(needsRecord){
        V(vkResetCommandBuffer(cmd,0),"Reset command buffer");VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        bi.flags=warp?VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT:0;
        V(vkBeginCommandBuffer(cmd,&bi),"Begin command buffer");Barrier(true,selected);'''),
 ('Barrier(false,selected);V(vkEndCommandBuffer(cmd),"End command buffer");',
  '''Barrier(false,selected);V(vkEndCommandBuffer(cmd),"End command buffer");
        if(cached){cached->pitch=pitch;cached->recorded=true;}
        }
        const VkCommandBuffer submittedCmd=cmd;
        cmd=originalCmd;'''),
 ('submit.pCommandBuffers=&cmd;submit.signalSemaphoreCount=2;',
  'submit.pCommandBuffers=&submittedCmd;submit.signalSemaphoreCount=2;'),
 ('void DropSwap(){if(!device)return;',
  'void DropSwap(){if(!device)return;ClearCachedDraws();'),
 ('void DropOutput(){',
  'void DropOutput(){ClearCachedDraws();'),
])

# Measure kernel interval on the GPU, not CPU poll time alone.
edit('src/cuda_driver.h',[
 ('FG_DRIVER(recordEvent,cuEventRecord);',
  'FG_DRIVER(recordEvent,cuEventRecord);\n    FG_DRIVER(elapsedEvent,cuEventElapsedTime);'),
])
edit('src/cuda_pipeline.h',[
 ('CUevent generationReady{};',
  'CUevent generationReady{},generationGpuStart{},generationGpuEnd{};\n    double generationGpuMs=0.;'),
 ('generationReady=cu.event();',
  '''generationReady=cu.event();
        cu.check(cu.createEvent(&generationGpuStart,CU_EVENT_DEFAULT),"Create generation GPU start timer");
        cu.check(cu.createEvent(&generationGpuEnd,CU_EVENT_DEFAULT),"Create generation GPU end timer");'''),
 ('const double measured=double(q.QuadPart-generationStarted.QuadPart)/double(generationClock.QuadPart);',
  '''const double measured=double(q.QuadPart-generationStarted.QuadPart)/double(generationClock.QuadPart);
        float gpuMs=0.f;
        if(cu.elapsedEvent(&gpuMs,generationGpuStart,generationGpuEnd)==CUDA_SUCCESS&&gpuMs>=0.f)
            generationGpuMs=.85*generationGpuMs+.15*double(gpuMs);'''),
 ('generationLead=std::clamp(.85*generationLead+.15*(measured+.00015),.0002,.002);',
  'generationLead=std::clamp(.85*generationLead+.15*(std::max(measured,generationGpuMs*.001)+.00015),.0002,.002);'),
 ('        cu.launch(renderKernel,generationStream,target.width,target.height,args);',
  '''        cu.check(cu.recordEvent(generationGpuStart,generationStream),"Timestamp generation start");
        cu.launch(renderKernel,generationStream,target.width,target.height,args);
        cu.check(cu.recordEvent(generationGpuEnd,generationStream),"Timestamp generation end");'''),
 ('if(generationReady)cu.destroyEvent(generationReady);',
  '''if(generationGpuEnd)cu.destroyEvent(generationGpuEnd);
        if(generationGpuStart)cu.destroyEvent(generationGpuStart);
        if(generationReady)cu.destroyEvent(generationReady);'''),
 # Publish already prepared generated output on its own stream rather than
 # inserting a redundant event wait on the high-priority real stream.
 ('cu.waitSemaphore(outputSemaphore,&wait,1,displayStream)',
  'cu.waitSemaphore(outputSemaphore,&wait,1,directOutput?displayStream:generationStream)'),
 ('            cu.check(cu.waitEvent(displayStream,generationReady,0),"Publish generated output to Vulkan");',
  '            // Generation stream already owns the completed output.'),
 ('cu.signalSemaphore(outputSemaphore,&signal,1,displayStream)',
  'cu.signalSemaphore(outputSemaphore,&signal,1,directOutput?displayStream:generationStream)'),
])

# Dedicated message-only window inside the existing FG worker process.
# Register only when warp is enabled; no game injection or hooks. The original
# UI raw handler remains for compatibility but is not registered in this worker.
# Same focus gate, relative mouse data and existing prediction mathematics.
edit('src/main.cpp',[
 ('        if(warp){RAWINPUTDEVICE mouse{0x01,0x02,RIDEV_INPUTSINK,g_control};if(!RegisterRawInputDevices(&mouse,1,sizeof(mouse)))return 6;g_rawMouseRegistered=true;}',
  '''        struct DedicatedMouse {
            HANDLE ready=nullptr;
            std::thread worker;
            DWORD threadId=0;
            bool ok=false;
            static LRESULT CALLBACK Proc(HWND hwnd,UINT msg,WPARAM wp,LPARAM lp){
                if(msg==WM_INPUT){
                    DWORD fgPid=0;HWND fg=GetForegroundWindow();
                    if(fg)GetWindowThreadProcessId(fg,&fgPid);
                    RAWINPUT raw{};UINT bytes=sizeof(raw);
                    if(fgPid&&fgPid==g_mouseTargetPid.load(std::memory_order_acquire)&&
                       GetRawInputData(reinterpret_cast<HRAWINPUT>(lp),RID_INPUT,&raw,&bytes,sizeof(RAWINPUTHEADER))==bytes&&
                       raw.header.dwType==RIM_TYPEMOUSE&&!(raw.data.mouse.usFlags&MOUSE_MOVE_ABSOLUTE)){
                        const auto packed=fgcam::addMouse(g_mousePacked.load(std::memory_order_relaxed),raw.data.mouse.lLastX,raw.data.mouse.lLastY);
                        g_mousePacked.store(packed,std::memory_order_release);
                        g_lateMouse.push(packed,MouseClockMs(),raw.data.mouse.lLastX,raw.data.mouse.lLastY);
                    }
                }
                return DefWindowProcW(hwnd,msg,wp,lp);
            }
            bool Start(){
                ready=CreateEventW(nullptr,TRUE,FALSE,nullptr);
                if(!ready)return false;
                try{worker=std::thread([this]{
                    SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
                    threadId=GetCurrentThreadId();
                    WNDCLASSW wc{};wc.lpfnWndProc=Proc;wc.hInstance=GetModuleHandleW(nullptr);wc.lpszClassName=L"FGDedicatedMouseV3";
                    const ATOM atom=RegisterClassW(&wc);
                    HWND hwnd=atom?CreateWindowExW(0,wc.lpszClassName,L"",0,0,0,0,0,HWND_MESSAGE,nullptr,wc.hInstance,nullptr):nullptr;
                    if(hwnd){RAWINPUTDEVICE mouse{0x01,0x02,RIDEV_INPUTSINK,hwnd};ok=RegisterRawInputDevices(&mouse,1,sizeof(mouse))!=FALSE;}
                    SetEvent(ready);
                    if(ok){MSG m{};while(GetMessageW(&m,nullptr,0,0)>0){TranslateMessage(&m);DispatchMessageW(&m);}
                        RAWINPUTDEVICE remove{0x01,0x02,RIDEV_REMOVE,nullptr};RegisterRawInputDevices(&remove,1,sizeof(remove));}
                    if(hwnd)DestroyWindow(hwnd);
                    if(atom)UnregisterClassW(wc.lpszClassName,wc.hInstance);
                });}catch(...){return false;}
                return WaitForSingleObject(ready,INFINITE)==WAIT_OBJECT_0&&ok;
            }
            ~DedicatedMouse(){
                if(worker.joinable()){
                    if(ok)PostThreadMessageW(threadId,WM_QUIT,0,0);
                    worker.join();
                }
                if(ready)CloseHandle(ready);
            }
        } dedicatedMouse;
        if(warp&&!dedicatedMouse.Start())return 6;'''),
])
with (fg/'README.md').open('a',encoding='utf-8') as f:
    f.write('\n## Parallel V3\nUnwarped Vulkan commands are cached per source allocation and swap image after first use; pitch changes re-record and resize/output destruction invalidates the cache. The NGX path retains fresh recording, existing geometry and last-moment pose binding. Generated output timeline wait/signal moves onto the existing generation stream; real display stream retains its own timeline. GPU event timing supplements the bounded adaptive lead, with no blocking measurement or disk logs. Frame Warp worker collects relative raw mouse input on a dedicated above-normal message thread only when enabled, retaining focus checks and conservative prediction. One graphics submission in flight, one generated output, existing NvOFA/extrapolation math and all image formats retained. Earlier flow execution, multi-output buffering, direct NGX output and extra in-flight graphics resources are not part of this experiment. Compile and target-GPU runtime validation required.\n')
print('Parallel V3 command cache, isolated generation publish, GPU timers, dedicated raw input applied.')
