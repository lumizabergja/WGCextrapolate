#include "shared.h"
#include <mmsystem.h>
#include <algorithm>
static bool quit=false;
static LRESULT CALLBACK windowProc(HWND w,UINT msg,WPARAM wp,LPARAM lp){
    if(msg==WM_NCHITTEST)return HTTRANSPARENT;
    if(msg==WM_MOUSEACTIVATE)return MA_NOACTIVATE;
    if(msg==WM_ERASEBKGND)return 1;
    if(msg==WM_HOTKEY||msg==WM_DESTROY||msg==WM_CLOSE){quit=true;return 0;}
    return DefWindowProcW(w,msg,wp,lp);
}
static void pump(){MSG m;while(PeekMessageW(&m,nullptr,0,0,PM_REMOVE)){if(m.message==WM_QUIT)quit=true;TranslateMessage(&m);DispatchMessageW(&m);}}
template<class T>static ComPtr<T> importObject(ID3D12Device* dev,const std::wstring& n){
    Handle h;hr(dev->OpenSharedHandleByName(n.c_str(),GENERIC_ALL,&h.h));
    ComPtr<T> o;hr(dev->OpenSharedHandle(h.h,IID_PPV_ARGS(&o)));return o;
}
// V1 overlay geometry: the selected game's client rectangle, not monitor bounds.
static bool visibleRect(HWND game,RECT& r){
    if(!IsWindowVisible(game)||IsIconic(game)||GetForegroundWindow()!=game||
       !GetClientRect(game,&r)||r.right<=0||r.bottom<=0)return false;
    POINT pt{};if(!ClientToScreen(game,&pt))return false;
    OffsetRect(&r,pt.x,pt.y);return true;
}
// Recovered V1 display.h Blit: one native BGRA copy, no scaling shader.
struct Blit {
    ComPtr<ID3D12GraphicsCommandList> list;
    void record(ID3D12Device* device,ID3D12CommandAllocator* pool,
                ID3D12Resource* source,ID3D12Resource* back,UINT w,UINT h,UINT stride){
        if(stride<w||stride%64||UINT64(stride)*h*4>source->GetDesc().Width)
            throw std::runtime_error("Invalid BGRA copy pitch");
        hr(device->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,pool,nullptr,IID_PPV_ARGS(&list)));
        D3D12_TEXTURE_COPY_LOCATION dst{},src{};
        dst.pResource=back;dst.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        src.pResource=source;src.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        src.PlacedFootprint.Footprint={DXGI_FORMAT_B8G8R8A8_UNORM,w,h,1,stride*4};
        barrier(list.Get(),back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_COPY_DEST);
        list->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
        barrier(list.Get(),back,D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_PRESENT);
        hr(list->Close());
    }
};
struct Input{ComPtr<ID3D12Resource> buffer;ComPtr<ID3D12Fence> fence;Blit blits[2];};
struct Presenter{
    HWND w{};UINT outW{},outH{},presentFlags{};
    ComPtr<IDXGIFactory4> factory;ComPtr<ID3D12Device> dev;ComPtr<ID3D12CommandQueue> queue;
    ComPtr<IDXGISwapChain3> swap;
    ComPtr<ID3D12Resource> back[2];ComPtr<ID3D12CommandAllocator> alloc;
    ComPtr<ID3D12Fence> localFence;Handle latency,event;UINT64 localPoint{};
    Input in[slots];
    void init(HWND window,const Session& s,LONG64 gen){
        w=window;dev=makeDevice(s.adapter,factory);
        for(int i=0;i<slots;i++){in[i].buffer=importObject<ID3D12Resource>(dev.Get(),name(gen,L"buffer",i));in[i].fence=importObject<ID3D12Fence>(dev.Get(),name(gen,L"fence",i));}
        D3D12_COMMAND_QUEUE_DESC q{};q.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;hr(dev->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)));
        hr(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&alloc)));
        hr(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&localFence)));
        event.h=CreateEventW(nullptr,FALSE,FALSE,nullptr);require(event.h!=nullptr,"GPU completion event failed");
        outW=s.width;outH=s.height;
        DXGI_SWAP_CHAIN_DESC1 d{};d.Width=outW;d.Height=outH;d.Format=DXGI_FORMAT_B8G8R8A8_UNORM;
        d.SampleDesc.Count=1;d.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;d.BufferCount=2;
        d.SwapEffect=DXGI_SWAP_EFFECT_FLIP_DISCARD;d.Scaling=DXGI_SCALING_STRETCH;d.AlphaMode=DXGI_ALPHA_MODE_IGNORE;
        d.Flags=DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;
        ComPtr<IDXGIFactory5> f5;BOOL tearing=FALSE;
        if(SUCCEEDED(factory.As(&f5))&&SUCCEEDED(f5->CheckFeatureSupport(DXGI_FEATURE_PRESENT_ALLOW_TEARING,&tearing,sizeof tearing))&&tearing){
            d.Flags|=DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING;presentFlags=DXGI_PRESENT_ALLOW_TEARING;
        }
        ComPtr<IDXGISwapChain1> sc;hr(factory->CreateSwapChainForHwnd(queue.Get(),w,&d,nullptr,nullptr,&sc));
        hr(factory->MakeWindowAssociation(w,DXGI_MWA_NO_ALT_ENTER));hr(sc.As(&swap));hr(swap->SetMaximumFrameLatency(1));
        latency.h=swap->GetFrameLatencyWaitableObject();require(latency.h!=nullptr,"DXGI latency waitable object unavailable");
        for(UINT i=0;i<2;i++)hr(swap->GetBuffer(i,IID_PPV_ARGS(&back[i])));
        for(auto& input:in)for(UINT i=0;i<2;i++)input.blits[i].record(dev.Get(),alloc.Get(),input.buffer.Get(),back[i].Get(),s.width,s.height,s.stride);
    }
    void sync(){
        if(!localPoint)return;
        auto completed=localFence->GetCompletedValue();require(completed!=UINT64_MAX,"GPU removed");
        if(completed<localPoint){
            hr(localFence->SetEventOnCompletion(localPoint,event.h));
            require(WaitForSingleObject(event.h,3000)==WAIT_OBJECT_0,"DX12 GPU timeout");
        }
    }
    bool draw(Session& s,int i,UINT64 point){
        auto& input=in[i];
        auto ready=WaitForSingleObject(latency.h,20);
        if(ready==WAIT_TIMEOUT)return false;
        require(ready==WAIT_OBJECT_0,"Swap chain wait failed");
        sync();UINT bi=swap->GetCurrentBackBufferIndex();
        hr(queue->Wait(input.fence.Get(),point));ID3D12CommandList* lists[]={input.blits[bi].list.Get()};
        queue->ExecuteCommandLists(1,lists);
        hr(queue->Signal(input.fence.Get(),point+1));hr(queue->Signal(localFence.Get(),++localPoint));
        HRESULT result=swap->Present(0,presentFlags);hr(result);
        sync();return true;
    }
    ~Presenter(){if(queue&&localFence&&event.h){try{sync();}catch(...){}}}
};
static void play(HWND window,Directory& dir,LONG64 gen){
    Mapping<Session> mapping;mapping.open(name(gen,L"session"),false);auto& s=*mapping.p;
    require(s.version==1&&s.width&&s.height&&s.stride>=s.width&&s.stride%64==0&&UINT64(s.stride)*s.height*4<=s.capacity,"Invalid capture metadata");
    Handle owner;owner.h=OpenProcess(SYNCHRONIZE,FALSE,s.owner);if(!ownerAlive(owner.h))return;
    Handle wake;wake.h=OpenEventW(SYNCHRONIZE,FALSE,name(gen,L"wake").c_str());require(wake.h!=nullptr,"Frame event missing");
    Presenter p;p.init(window,s,gen);LONG64 last=0;
    HWND game=reinterpret_cast<HWND>(s.hwnd);bool shown=false;RECT lastRect{};ULONGLONG heartbeat=0;
    while(!quit&&load64(&dir.generation)==gen&&ownerAlive(owner.h)&&IsWindow(game)){
        pump();RECT r{};DWORD pid{};GetWindowThreadProcessId(game,&pid);
        if(pid!=s.pid||!visibleRect(game,r)){if(shown){ShowWindow(window,SW_HIDE);shown=false;}WaitForSingleObject(wake.h,10);continue;}
        if(shown&&!EqualRect(&lastRect,&r)){SetWindowPos(window,HWND_TOPMOST,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_NOACTIVATE|SWP_SHOWWINDOW);lastRect=r;}
        int best=-1;LONG64 sequence=last;
        for(int i=0;i<slots;i++){
            auto& slot=s.slot[i];if(load(&slot.state)!=READY)continue;
            auto seq=load64(&slot.seq);auto point=UINT64(load64(&slot.point));auto done=p.in[i].fence->GetCompletedValue();
            require(done!=UINT64_MAX,"GPU removed");if(seq>sequence&&done>=point){best=i;sequence=seq;}
        }
        if(best<0){if(shown&&GetTickCount64()-heartbeat>=200){ShowWindow(window,SW_HIDE);shown=false;}WaitForSingleObject(wake.h,2);continue;}
        auto& slot=s.slot[best];if(!cas(&slot.state,READY,READING))continue;
        auto point=UINT64(load64(&slot.point));sequence=load64(&slot.seq);
        // Recheck after claiming: producer could have replaced the old READY slot.
        if(sequence<=last||p.in[best].fence->GetCompletedValue()<point){InterlockedExchange(&slot.state,READY);continue;}
        bool rendered=p.draw(s,best,point);
        if(rendered){last=sequence;InterlockedExchange(&slot.state,FREE);heartbeat=GetTickCount64();
            if(!shown&&visibleRect(game,r)){shown=SetWindowPos(window,HWND_TOPMOST,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_NOACTIVATE|SWP_SHOWWINDOW)!=FALSE;lastRect=r;}
        }
        else InterlockedExchange(&slot.state,READY);
    }
    ShowWindow(window,SW_HIDE);
}
int WINAPI wWinMain(HINSTANCE h,HINSTANCE,LPWSTR,int){
    SetProcessDPIAware();timeBeginPeriod(1);
    Handle singleton;singleton.h=CreateMutexW(nullptr,TRUE,L"Local\\FG.SplitDX12.PresenterMutex.v1");
    if(!singleton.h||GetLastError()==ERROR_ALREADY_EXISTS){timeEndPeriod(1);return 1;}
    WNDCLASSW wc{};wc.hInstance=h;wc.lpszClassName=L"FGSplitPresenter";wc.lpfnWndProc=windowProc;wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    RegisterClassW(&wc);
    HWND w=CreateWindowExW(WS_EX_TRANSPARENT|WS_EX_NOACTIVATE|WS_EX_LAYERED|WS_EX_TOOLWINDOW,wc.lpszClassName,L"FG DX12 Presenter",WS_POPUP,0,0,1,1,nullptr,nullptr,h,nullptr);
    if(!w){timeEndPeriod(1);return 1;}
    if(!SetLayeredWindowAttributes(w,0,255,LWA_ALPHA)){
        MessageBoxW(nullptr,L"Cannot create V1 click-through display.",L"FG Presenter",MB_ICONERROR);DestroyWindow(w);timeEndPeriod(1);return 1;
    }
    if(!RegisterHotKey(w,1,MOD_CONTROL|MOD_ALT|MOD_NOREPEAT,VK_F12)){
        MessageBoxW(nullptr,L"Could not register Ctrl+Alt+F12 to exit Presenter.",L"FG Presenter",MB_ICONERROR);
        DestroyWindow(w);timeEndPeriod(1);return 1;
    }
    LONG64 failed=0;
    while(!quit){
        pump();
        try{
            Mapping<Directory> dir;dir.open(directoryName,false);
            LONG64 gen=load64(&dir.p->generation);
            if(gen&&gen!=failed){
                try{play(w,*dir.p,gen);}catch(const std::exception& e){ShowWindow(w,SW_HIDE);failed=gen;MessageBoxA(nullptr,e.what(),"FG DX12 Presenter",MB_ICONERROR);}
            }
        }catch(const std::exception&){}
        Sleep(20);
    }
    UnregisterHotKey(w,1);DestroyWindow(w);timeEndPeriod(1);return 0;
}
