#include "shared.h"
#include <atomic>
#include <thread>
#include <vector>
#include <algorithm>
#include "driver.h"
#include "capture.h"
struct Export {
    ComPtr<ID3D12Resource> resource;ComPtr<ID3D12Fence> fence;
    Handle memHandle,fenceHandle;CUexternalMemory memory{};CUexternalSemaphore sem{};CUdeviceptr ptr{};
    void init(ID3D12Device* dev,UINT64 capacity,LONG64 gen,int i){
        auto d=bufferDesc(capacity);D3D12_HEAP_PROPERTIES hp{};hp.Type=D3D12_HEAP_TYPE_DEFAULT;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        hr(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_SHARED,&d,D3D12_RESOURCE_STATE_COMMON,nullptr,IID_PPV_ARGS(&resource)));
        hr(dev->CreateFence(0,D3D12_FENCE_FLAG_SHARED,IID_PPV_ARGS(&fence)));
        hr(dev->CreateSharedHandle(resource.Get(),nullptr,GENERIC_ALL,name(gen,L"buffer",i).c_str(),&memHandle.h));
        hr(dev->CreateSharedHandle(fence.Get(),nullptr,GENERIC_ALL,name(gen,L"fence",i).c_str(),&fenceHandle.h));
        CUDA_EXTERNAL_MEMORY_HANDLE_DESC md{};md.type=CU_EXTERNAL_MEMORY_HANDLE_TYPE_D3D12_RESOURCE;
        md.handle.win32.handle=memHandle.h;md.size=dev->GetResourceAllocationInfo(0,1,&d).SizeInBytes;
        md.flags=CUDA_EXTERNAL_MEMORY_DEDICATED;check(cuImportExternalMemory(&memory,&md));
        CUDA_EXTERNAL_MEMORY_BUFFER_DESC bd{};bd.size=d.Width;check(cuExternalMemoryGetMappedBuffer(&ptr,memory,&bd));
        CUDA_EXTERNAL_SEMAPHORE_HANDLE_DESC sd{};sd.type=CU_EXTERNAL_SEMAPHORE_HANDLE_TYPE_D3D12_FENCE;sd.handle.win32.handle=fenceHandle.h;
        check(cuImportExternalSemaphore(&sem,&sd));
    }
    void publish(UINT64 val){
        CUDA_EXTERNAL_SEMAPHORE_SIGNAL_PARAMS p{};p.params.fence.value=val;
        check(cuSignalExternalSemaphoresAsync(&sem,&p,1,0));
    }
    void acquire(UINT64 val){
        if(!val)return;CUDA_EXTERNAL_SEMAPHORE_WAIT_PARAMS p{};p.params.fence.value=val;
        check(cuWaitExternalSemaphoresAsync(&sem,&p,1,0));
    }
    ~Export(){if(ptr||memory||sem)cuCtxSynchronize();if(ptr)cuMemFree(ptr);if(sem)cuDestroyExternalSemaphore(sem);if(memory)cuDestroyExternalMemory(memory);}
};
static HWND panel,combo,refreshButton,startButton,stopButton,statusLabel;
static std::vector<HWND> targets;
static std::atomic<bool> running{false};
static std::thread worker;
static Mapping<Directory> directory;
constexpr UINT Done=WM_APP+1,StatusMessage=WM_APP+2;
static void report(const char* msg){PostMessageW(panel,StatusMessage,0,reinterpret_cast<LPARAM>(new std::string(msg)));}
static BOOL CALLBACK enumerate(HWND w,LPARAM){
    if(!IsWindowVisible(w)||GetWindow(w,GW_OWNER)||w==panel)return TRUE;
    wchar_t title[512];if(!GetWindowTextW(w,title,512))return TRUE;
    DWORD pid{};GetWindowThreadProcessId(w,&pid);if(!pid||pid==GetCurrentProcessId())return TRUE;
    RECT rc{};GetClientRect(w,&rc);if(rc.right<160||rc.bottom<100)return TRUE;
    std::wstring label=std::wstring(title)+L"  [PID "+std::to_wstring(pid)+L"]";
    auto row=SendMessageW(combo,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(label.c_str()));
    if(row>=0){targets.push_back(w);SendMessageW(combo,CB_SETITEMDATA,row,targets.size()-1);}return TRUE;
}
static void refresh(){targets.clear();SendMessageW(combo,CB_RESETCONTENT,0,0);EnumWindows(enumerate,0);if(!targets.empty())SendMessageW(combo,CB_SETCURSEL,0,0);}
// Start the independent presenter from beside Capture.exe, not the current working directory.
static void ensurePresenter(){
    Handle existing;
    existing.h=OpenMutexW(SYNCHRONIZE,FALSE,L"Local\\FG.SplitDX12.PresenterMutex.v1");
    if(existing.h)return;
    std::wstring exe(32768,L'\0');
    DWORD count=GetModuleFileNameW(nullptr,exe.data(),static_cast<DWORD>(exe.size()));
    require(count&&count<exe.size(),"Cannot locate Capture.exe");
    exe.resize(count);auto slash=exe.find_last_of(L"\\/");
    require(slash!=std::wstring::npos,"Cannot locate executable folder");
    std::wstring folder=exe.substr(0,slash+1);
    exe=folder+L"Presenter.exe";
    DWORD attr=GetFileAttributesW(exe.c_str());
    require(attr!=INVALID_FILE_ATTRIBUTES&&!(attr&FILE_ATTRIBUTE_DIRECTORY),"Presenter.exe missing beside Capture.exe");
    std::wstring command=L"\""+exe+L"\"";
    STARTUPINFOW si{};si.cb=sizeof si;si.dwFlags=STARTF_USESHOWWINDOW;si.wShowWindow=SW_SHOWNOACTIVATE;
    PROCESS_INFORMATION pi{};
    if(!CreateProcessW(exe.c_str(),command.data(),nullptr,nullptr,FALSE,0,nullptr,folder.c_str(),&si,&pi))
        throw std::runtime_error("Cannot start Presenter.exe (Win32 "+std::to_string(GetLastError())+")");
    CloseHandle(pi.hThread);CloseHandle(pi.hProcess);
}
static bool focusGame(HWND game,DWORD pid){
    if(IsIconic(game))ShowWindowAsync(game,SW_RESTORE);
    SetForegroundWindow(game);
    DWORD foreground{};GetWindowThreadProcessId(GetForegroundWindow(),&foreground);
    if(foreground==pid)return true;
    FLASHWINFO flash{sizeof(FLASHWINFO),game,FLASHW_TRAY,3,0};FlashWindowEx(&flash);
    return false;
}
static void capture(HWND game,DWORD pid){
    LONG64 gen=0;
    try{
        gpu::load();Capture cap;cap.open(pid);
        CUdevice gpuId{};check(cuCtxGetDevice(&gpuId));LUID luid{};unsigned node{};
        check(cuDeviceGetLuid(reinterpret_cast<char*>(&luid),&node,gpuId));
        ComPtr<IDXGIFactory4> factory;auto dev=makeDevice(luid,factory);
        LARGE_INTEGER t{};QueryPerformanceCounter(&t);gen=t.QuadPart;
        // Probe the original NvFBC pitch before publishing a session. V1 copies
        // aligned rows directly; only non-256-byte-aligned pitches need a GPU repack.
        struct Scratch {CUdeviceptr ptr{};~Scratch(){if(ptr){cuCtxSynchronize();cuMemFree(ptr);}}} scratch;
        check(cuMemAlloc(&scratch.ptr,cap.capacity));
        cap.color[0]=scratch.ptr;cap.grab(0);check(cuEventSynchronize(cap.ready[0]));
        const bool repack=(cap.stride%64)!=0;
        const UINT pitch=repack?((cap.width+63)&~63u):cap.stride;
        const UINT64 capacity=std::max<UINT64>(cap.capacity,UINT64(pitch)*cap.height*4);
        using Copy2D=CUresult (CUDAAPI *)(const CUDA_MEMCPY2D*);
        Copy2D copy2D=nullptr;
        if(repack){
            copy2D=reinterpret_cast<Copy2D>(GetProcAddress(GetModuleHandleW(L"nvcuda.dll"),"cuMemcpy2DUnaligned_v2"));
            require(copy2D!=nullptr,"CUDA GPU row-repack API unavailable");
        }else{check(cuMemFree(scratch.ptr));scratch.ptr=0;}
        Mapping<Session> session;session.open(name(gen,L"session"),true);auto& m=*session.p;
        ZeroMemory(&m,sizeof m);m.version=1;m.owner=GetCurrentProcessId();m.pid=pid;m.hwnd=reinterpret_cast<UINT64>(game);m.adapter=luid;m.capacity=capacity;
        Handle wake;wake.h=CreateEventW(nullptr,FALSE,FALSE,name(gen,L"wake").c_str());require(wake.h!=nullptr,"Frame event creation failed");
        Export buf[slots];for(int i=0;i<slots;i++){buf[i].init(dev.Get(),capacity,gen,i);cap.color[i]=repack?scratch.ptr:buf[i].ptr;}
        bool published=false;LONG64 sequence=0;int cursor=0;
        struct Unpublish{~Unpublish(){InterlockedExchange64(&directory.p->generation,0);}} guard;
        while(running.load()&&IsWindow(game)){
            DWORD current{};GetWindowThreadProcessId(game,&current);if(current!=pid)break;
            int chosen=-1;LONG old=0;
            for(int j=0;j<slots;j++){
                int i=(cursor+j)%slots;auto& s=m.slot[i];LONG state=load(&s.state);
                if(state!=FREE&&state!=READY)continue;
                auto point=UINT64(load64(&s.point));auto done=buf[i].fence->GetCompletedValue();
                require(done!=UINT64_MAX,"GPU removed");
                if(done<point+(state==FREE&&point?1:0))continue;
                if(cas(&s.state,state,WRITING)){chosen=i;old=state;break;}
            }
            if(chosen<0){Sleep(0);continue;}
            auto& s=m.slot[chosen];auto& b=buf[chosen];
            UINT64 prior=UINT64(load64(&s.point));
            if(old==FREE&&prior)b.acquire(prior+1);
            cap.grab(chosen);
            if(repack){
                check(cuEventSynchronize(cap.ready[chosen]));
                CUDA_MEMCPY2D cp{};cp.srcMemoryType=CU_MEMORYTYPE_DEVICE;cp.srcDevice=scratch.ptr;cp.srcPitch=size_t(cap.stride)*4;
                cp.dstMemoryType=CU_MEMORYTYPE_DEVICE;cp.dstDevice=b.ptr;cp.dstPitch=size_t(pitch)*4;
                cp.WidthInBytes=size_t(cap.width)*4;cp.Height=cap.height;check(copy2D(&cp));
            }
            UINT64 next=prior?prior+2:1;
            b.publish(next);
            if(!published){m.width=cap.width;m.height=cap.height;m.stride=pitch;}
            InterlockedExchange64(&s.point,next);InterlockedExchange64(&s.seq,++sequence);
            InterlockedExchange(&s.state,READY);
            if(!published){InterlockedExchange64(&directory.p->generation,gen);published=true;report("Capturing - DX12 presenter auto-started");}
            SetEvent(wake.h);cursor=(chosen+1)%slots;
        }
        check(cuCtxSynchronize());
    }catch(const std::exception& e){report(e.what());}
    InterlockedExchange64(&directory.p->generation,0);
    running=false;PostMessageW(panel,Done,0,0);
}
static void buttons(bool active){EnableWindow(combo,!active);EnableWindow(refreshButton,!active);EnableWindow(startButton,!active);EnableWindow(stopButton,active);}
static HWND child(const wchar_t* type,const wchar_t* label,DWORD style,int x,int y,int w,int h,int id){
    auto c=CreateWindowW(type,label,WS_CHILD|WS_VISIBLE|style,x,y,w,h,panel,reinterpret_cast<HMENU>(INT_PTR(id)),GetModuleHandleW(nullptr),nullptr);
    SendMessageW(c,WM_SETFONT,reinterpret_cast<WPARAM>(GetStockObject(DEFAULT_GUI_FONT)),TRUE);return c;
}
static LRESULT CALLBACK proc(HWND w,UINT msg,WPARAM wp,LPARAM lp){
    switch(msg){
    case WM_CREATE:
        panel=w;combo=child(L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL,12,12,378,220,10);
        refreshButton=child(L"BUTTON",L"Refresh",0,12,48,118,30,11);
        startButton=child(L"BUTTON",L"Start",0,142,48,118,30,12);
        stopButton=child(L"BUTTON",L"Stop",0,272,48,118,30,13);
        statusLabel=child(L"STATIC",L"Select a game window.",SS_LEFT,12,90,378,42,14);buttons(false);refresh();return 0;
    case WM_COMMAND:
        switch(LOWORD(wp)){
        case 11:refresh();break;
        case 12:{
            LRESULT row=SendMessageW(combo,CB_GETCURSEL,0,0);if(row==CB_ERR||running)break;
            auto index=SendMessageW(combo,CB_GETITEMDATA,row,0);if(index<0||size_t(index)>=targets.size())break;
            HWND game=targets[size_t(index)];DWORD pid{};GetWindowThreadProcessId(game,&pid);if(!pid)break;
            if(worker.joinable())worker.join();
            try{ensurePresenter();}catch(const std::exception& e){SetWindowTextA(statusLabel,e.what());break;}
            bool focused=focusGame(game,pid);
            running=true;buttons(true);SetWindowTextW(statusLabel,focused?L"Starting NvFBC CUDA PID capture...":L"Starting capture - click the game if focus was blocked.");
            worker=std::thread(capture,game,pid);break;
        }
        case 13:running=false;EnableWindow(stopButton,FALSE);SetWindowTextW(statusLabel,L"Stopping...");break;
        }return 0;
    case StatusMessage:{auto s=reinterpret_cast<std::string*>(lp);SetWindowTextA(statusLabel,s->c_str());delete s;return 0;}
    case Done:if(worker.joinable())worker.join();buttons(false);return 0;
    case WM_CLOSE:if(worker.joinable()){running=false;worker.join();}DestroyWindow(w);return 0;
    case WM_DESTROY:PostQuitMessage(0);return 0;
    }
    return DefWindowProcW(w,msg,wp,lp);
}
int WINAPI wWinMain(HINSTANCE h,HINSTANCE,LPWSTR,int show){
    try{
        Handle singleton;singleton.h=CreateMutexW(nullptr,TRUE,L"Local\\FG.SplitDX12.CaptureMutex.v1");
        require(singleton.h&&GetLastError()!=ERROR_ALREADY_EXISTS,"Capture.exe is already running");
        directory.open(directoryName,true);InterlockedExchange64(&directory.p->generation,0);
        WNDCLASSW wc{};wc.lpfnWndProc=proc;wc.hInstance=h;wc.lpszClassName=L"FGSplitCapture";wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);wc.hbrBackground=reinterpret_cast<HBRUSH>(COLOR_WINDOW+1);
        RegisterClassW(&wc);auto w=CreateWindowW(wc.lpszClassName,L"FG Capture - NvFBC CUDA",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,CW_USEDEFAULT,CW_USEDEFAULT,420,178,nullptr,nullptr,h,nullptr);
        require(w!=nullptr,"Capture UI creation failed");ShowWindow(w,show);
        MSG m;while(GetMessageW(&m,nullptr,0,0)>0){TranslateMessage(&m);DispatchMessageW(&m);}return 0;
    }catch(const std::exception& e){MessageBoxA(nullptr,e.what(),"FG Capture",MB_ICONERROR);return 1;}
}
