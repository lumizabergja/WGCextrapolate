#pragma once
// V1 native path with the original mailbox and Blit, now in separate processes.
// No extrapolation. The only CUDA kernel retained is V1's row-alignment copy.
#include "device.inc"
inline std::wstring gpuName(const Shared& s,const wchar_t* part,int i=-1){
    auto n=L"Local\\FG.V1.NativeSplit."+std::to_wstring(s.sessionKey)+L"."+part;
    if(i>=0)n+=std::to_wstring(i);return n;
}
#include "display.h"
inline uint64_t ticks(){LARGE_INTEGER t{};QueryPerformanceCounter(&t);return uint64_t(t.QuadPart);}
inline double ticksSeconds(uint64_t n){static double hz=[](){LARGE_INTEGER f{};QueryPerformanceFrequency(&f);return double(f.QuadPart);}();return n/hz;}
struct DirectCopy{
    CUstream direct{};CUmodule module{};CUfunction align{};
    void open(bool repack){
        int least{},greatest{};check(cuCtxGetStreamPriorityRange(&least,&greatest));
        check(cuStreamCreateWithPriority(&direct,CU_STREAM_NON_BLOCKING,greatest));
        if(repack){check(cuModuleLoadData(&module,blackwell));check(cuModuleGetFunction(&align,module,"alignRows"));}
    }
    void repack(CUdeviceptr color,int stride,CUdeviceptr dst,int pitch,int w,int h){
        void* args[]={&color,&stride,&dst,&pitch,&w,&h};
        check(cuLaunchKernel(align,(w+31)/32,(h+7)/8,1,32,8,1,0,direct,args,nullptr));
    }
    ~DirectCopy(){if(direct)cuStreamSynchronize(direct);if(module)cuModuleUnload(module);if(direct)cuStreamDestroy(direct);}
};
inline bool captureTarget(Shared& s){
    HWND w=(HWND)(uintptr_t)s.window;DWORD pid{};
    return IsWindow(w)&&GetWindowThreadProcessId(w,&pid)&&pid==s.pid&&IsWindow((HWND)(uintptr_t)s.panel);
}
inline void produce(Shared& state){
    SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
    while(!state.stop&&!state.focus&&captureTarget(state))Sleep(8);
    if(state.stop||!captureTarget(state))return;
    state.phase=1;gpu::load();Capture cap;cap.open(state.pid);
    if(state.stop)return;
    state.phase=2;
    ComPtr<IDXGIFactory4> factory;hr(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    CUdevice gpu{};check(cuCtxGetDevice(&gpu));LUID luid{};unsigned node{};
    check(cuDeviceGetLuid(reinterpret_cast<char*>(&luid),&node,gpu));
    ComPtr<IDXGIAdapter1> adapter;hr(factory->EnumAdapterByLuid(luid,IID_PPV_ARGS(&adapter)));
    ComPtr<ID3D12Device> dev;hr(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&dev)));
    Buffer raw[3],aligned[3];
    // Original discovery grab goes directly into the original shared GPU buffer.
    for(int i=0;i<3;i++){
        raw[i].init(dev.Get(),cap.capacity,gpuName(state,L"raw",i).c_str(),gpuName(state,L"rawf",i).c_str());
        cap.color[i]=raw[i].ptr;
    }
    cap.grab(0);check(cuEventSynchronize(cap.ready[0]));
    if(state.stop)return;
    bool repack=cap.stride%64!=0;
    int pitch=repack?(cap.width+63)&~63:cap.stride;
    // Use distinct names only for the actual display buffers, retaining handles
    // for the complete session. For aligned captures these alias V1 raw resources.
    NTHandle exported[3],fences[3];
    for(int i=0;i<3;i++){
        if(repack)aligned[i].init(dev.Get(),UINT64(pitch)*cap.height*4);
        auto& b=repack?aligned[i]:raw[i];
        hr(dev->CreateSharedHandle(b.raw.Get(),nullptr,GENERIC_ALL,gpuName(state,L"buffer",i).c_str(),&exported[i].value));
        hr(dev->CreateSharedHandle(b.fence.Get(),nullptr,GENERIC_ALL,gpuName(state,L"fence",i).c_str(),&fences[i].value));
    }
    DirectCopy copy;copy.open(repack);
    NTHandle wake;wake.value=CreateEventW(nullptr,FALSE,FALSE,gpuName(state,L"wake").c_str());
    if(!wake.value)throw std::runtime_error("Cannot create V1 capture event");
    state.adapter=luid;state.pitch=pitch;state.w=int(cap.width);state.h=int(cap.height);state.padded=repack;
    state.gpuReady.store(1,std::memory_order_release);
    // V1 Latest: slot 1 producer, slot 0 consumer, slot 2 mailbox.
    int slot=1;
    while(!state.stop&&captureTarget(state)){
        if(!state.focus){Sleep(8);continue;}
        auto& b=repack?aligned[slot]:raw[slot];
        check(cuEventSynchronize(cap.ready[slot]));
        auto lastRead=state.readDone[slot].load(std::memory_order_acquire);
        if(lastRead){
            while(!state.stop){
                auto done=b.fence->GetCompletedValue();
                if(done==UINT64_MAX)throw std::runtime_error("GPU removed");
                if(done>=lastRead)break;
                Sleep(0);
            }
            if(state.stop)break;
            CUDA_EXTERNAL_SEMAPHORE_WAIT_PARAMS w{};w.params.fence.value=lastRead;
            check(cuWaitExternalSemaphoresAsync(&b.semaphore,&w,1,copy.direct));
        }
        // The same slot can have been replaced without presentation. Its preceding
        // CUDA write must still have completed before reuse, including repack reads.
        check(cuStreamSynchronize(copy.direct));
        if(state.stop)break;
        cap.grab(slot);
        state.stamp[slot]=ticks();
        check(cuStreamWaitEvent(copy.direct,cap.ready[slot],0));
        if(repack)copy.repack(cap.color[slot],cap.stride,b.ptr,pitch,cap.width,cap.height);
        auto point=state.written[slot].load(std::memory_order_relaxed)+2;
        CUDA_EXTERNAL_SEMAPHORE_SIGNAL_PARAMS signal{};signal.params.fence.value=point;
        check(cuSignalExternalSemaphoresAsync(&b.semaphore,&signal,1,copy.direct));
        state.written[slot].store(point,std::memory_order_release);
        slot=state.mailbox.publish(slot);
        SetEvent(wake.value);
    }
    check(cuCtxSynchronize());
}
inline int grabMain(HANDLE map){
    auto* s=static_cast<Shared*>(MapViewOfFile(map,FILE_MAP_ALL_ACCESS,0,0,sizeof(Shared)));
    CloseHandle(map);if(!s)return 2;
    int result=0;
    try{produce(*s);}catch(const std::exception& e){
        if(!s->stop){std::snprintf(s->captureError,sizeof(s->captureError),"%s",e.what());result=1;}
    }catch(...){if(!s->stop){std::snprintf(s->captureError,sizeof(s->captureError),"Unexpected capture error");result=1;}}
    s->stop=1;UnmapViewOfFile(s);return result;
}
// Process-local flag; the Shared ABI and capture worker are unchanged.
inline std::atomic<bool> presenterConfig{false};
// Original session.h owns the original layered overlay on its window thread.
// This runs on its separate rendering thread, and only consumes real captures.
inline void runSession(Shared& state,HWND overlay){
    SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
    while(!state.stop&&!state.gpuReady.load(std::memory_order_acquire))Sleep(1);
    if(state.stop)return;
    NTHandle wake;wake.value=OpenEventW(SYNCHRONIZE,FALSE,gpuName(state,L"wake").c_str());
    if(!wake.value)throw std::runtime_error("Cannot open capture event");
    Display display;display.allocate(state);
    display.attach(overlay,UINT(state.w.load()),UINT(state.h.load()),state.pitch);
    state.tearing=!!display.flags;state.native=0;state.phase=3;
    Stats stats;stats.since=secondsNow();int current=0;
    bool admitted=false,hadFocus=false;double focusAfter=0;
    UINT64 currentPoint=0;
    while(!state.stop){
        bool configuring=presenterConfig.load(std::memory_order_acquire);
        if(!state.focus&&!configuring){
            hadFocus=false;state.heartbeat=0;
            WaitForSingleObject(wake.value,10);continue;
        }
        if(!hadFocus){hadFocus=true;focusAfter=secondsNow();stats=Stats{};stats.since=focusAfter;stats.baseDrops=state.mailbox.replaced.load();}
        if(!state.mailbox.pending()&&!(configuring&&currentPoint)){WaitForSingleObject(wake.value,8);continue;}
        if(!admitted){
            DWORD rc=WaitForSingleObject(display.available.value,2);
            if(rc==WAIT_TIMEOUT)continue;
            if(rc!=WAIT_OBJECT_0)throw std::runtime_error("DXGI frame wait failed");
            admitted=true;
        }
        configuring=presenterConfig.load(std::memory_order_acquire);
        if(state.stop||(!state.focus&&!configuring))continue;
        if(!state.mailbox.pending()){
            // Keep ReShade GUI alive with the last real frame in config mode.
            // Flush the extra GPU read before handing this slot to the producer.
            if(configuring&&currentPoint){
                double submitted{};
                display.present(display.raw[current],currentPoint,submitted);
                display.flush();
                admitted=false;
                state.heartbeat=GetTickCount64();
            }
            continue;
        }
        current=state.mailbox.take(current);currentPoint=0;
        double stamp=ticksSeconds(state.stamp[current].load());
        if(stamp<focusAfter)continue;
        UINT64 point=state.written[current].load(std::memory_order_acquire);
        if(!point)continue;
        double submitted{};
        bool ok=display.present(display.raw[current],point,submitted);
        state.readDone[current].store(point+1,std::memory_order_release);
        currentPoint=point;
        admitted=false;
        if(ok){++stats.data.real;stats.submit.add(submitted-stamp);}
        state.heartbeat=GetTickCount64();
        stats.update(state,secondsNow(),state.mailbox.replaced.load());
    }
    if(hadFocus)stats.update(state,secondsNow(),state.mailbox.replaced.load(),true);
}
