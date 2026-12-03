#include "nvfbc_cuda_capture.h"
#include "protocol.h"
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#include <objbase.h>
#include <array>
#include <atomic>
#include <mutex>
#include <thread>
#include <string>
#include <stdexcept>
#include <cwchar>
#include <limits>
using Microsoft::WRL::ComPtr;
using namespace bridge;
namespace {
constexpr wchar_t pipeName[]=L"\\\\.\\pipe\\FGSurgeBridge.v1";
struct H {HANDLE h=nullptr; ~H(){if(h&&h!=INVALID_HANDLE_VALUE)CloseHandle(h);} H()=default;H(const H&)=delete;H& operator=(const H&)=delete;};
struct Error{std::wstring text;};
void check(bool yes,const wchar_t* why){if(!yes)throw Error{why};}
void hr(HRESULT r,const wchar_t* why){if(FAILED(r))throw Error{std::wstring(why)+L" (HRESULT "+std::to_wstring(static_cast<unsigned long>(r))+L")"};}
std::atomic<bool> stop{false},running{false};
std::mutex statusMutex;
std::wstring status=L"Idle. Requires a compatible external receiver; stock DraFG is not supported.";
void say(std::wstring s){std::lock_guard<std::mutex> l(statusMutex);status=std::move(s);}
void io(HANDLE pipe,void* data,DWORD size,bool write){
    auto* p=static_cast<unsigned char*>(data);
    while(size){
        if(stop.load())throw Error{L"Stopped."};
        H event;event.h=CreateEventW(nullptr,TRUE,FALSE,nullptr);check(event.h!=nullptr,L"Cannot allocate pipe event.");
        OVERLAPPED ov{};ov.hEvent=event.h;DWORD n=0;
        BOOL result=write?WriteFile(pipe,p,size,&n,&ov):ReadFile(pipe,p,size,&n,&ov);
        if(!result){
            check(GetLastError()==ERROR_IO_PENDING,L"Receiver disconnected or pipe I/O failed.");
            const auto start=GetTickCount64();
            while(WaitForSingleObject(event.h,25)!=WAIT_OBJECT_0){
                if(stop.load()||GetTickCount64()-start>2000){
                    CancelIoEx(pipe,&ov);GetOverlappedResult(pipe,&ov,&n,TRUE);
                    throw Error{L"Stopped or receiver I/O timed out."};
                }
            }
            check(GetOverlappedResult(pipe,&ov,&n,FALSE)!=0,L"Receiver I/O failed.");
        }
        check(n>0&&n<=size,L"Receiver sent a truncated message.");size-=n;p+=n;
    }
}
template<class T> void send(HANDLE p,T m){io(p,&m,sizeof(m),true);}
template<class T> T receive(HANDLE p,Kind k){T m{};io(p,&m,sizeof(m),false);check(valid(m,k),L"Receiver protocol/version mismatch.");return m;}
struct CaptureCleanup{
    NvFbcCudaCaptureBackend& cap;
    ~CaptureCleanup(){cap.LeaveProducerThread();if(cap.InteropReady()){std::wstring ignored;cap.DrainWrites(ignored);}cap.Shutdown();}
};
void run(DWORD target,DWORD peer){
    // Nothing is captured before the explicitly selected local receiver agrees.
    H pipe;pipe.h=CreateFileW(pipeName,GENERIC_READ|GENERIC_WRITE,0,nullptr,OPEN_EXISTING,FILE_FLAG_OVERLAPPED,nullptr);
    check(pipe.h!=INVALID_HANDLE_VALUE,L"No FGSurgeBridge.v1 receiver found. Stock DraFG does not implement this interface.");
    ULONG actual=0;check(GetNamedPipeServerProcessId(pipe.h,&actual)&&actual==peer,L"Receiver PID does not match your selection.");
    H peerProcess;peerProcess.h=OpenProcess(SYNCHRONIZE,FALSE,peer);check(peerProcess.h!=nullptr,L"Cannot monitor selected receiver.");
    DWORD mode=PIPE_READMODE_BYTE;check(SetNamedPipeHandleState(pipe.h,&mode,nullptr,nullptr)!=0,L"Receiver must support byte-mode pipes.");
    send(pipe.h,Hello{make<Hello>(hello),GetCurrentProcessId(),target});
    auto r=receive<Reply>(pipe.h,reply);check((r.flags&required)==required,L"Receiver does not support native BGRA GPU buffers and timeline fences.");
    if(stop.load())throw Error{L"Stopped."};
    ComPtr<IDXGIFactory4> factory;hr(CreateDXGIFactory1(IID_PPV_ARGS(&factory)),L"Create GPU factory");
    LUID luid{r.adapter_low,r.adapter_high};ComPtr<IDXGIAdapter1> adapter;
    hr(factory->EnumAdapterByLuid(luid,IID_PPV_ARGS(&adapter)),L"Receiver adapter not found");
    DXGI_ADAPTER_DESC1 ad{};hr(adapter->GetDesc1(&ad),L"Read GPU adapter");
    check(ad.VendorId==0x10de&&!(ad.Flags&DXGI_ADAPTER_FLAG_SOFTWARE),L"Receiver must use a physical NVIDIA adapter.");
    ComPtr<ID3D12Device> device;hr(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&device)),L"Create shared-resource device");
    std::array<ComPtr<ID3D12Resource>,slots> buffers;ComPtr<ID3D12Fence> ready,release;
    std::array<H,slots+2> handles;
    NvFbcCudaCaptureBackend cap;CaptureCleanup cleanup{cap};std::wstring error;
    say(L"Receiver accepted. Initializing NvFBC CUDA (no capture fallback)...");
    if(!cap.Init(target,error))throw Error{L"NvFBC initialization: "+error};
    LARGE_INTEGER first{},frequency{};QueryPerformanceFrequency(&frequency);
    if(!cap.Preflight(first,error))throw Error{L"NvFBC preflight: "+error};
    check(cap.LastSourcePid()==target,L"NvFBC did not verify the selected source PID.");
    auto width=cap.SourceWidth(),height=cap.SourceHeight();
    const auto pitch64=std::uint64_t(cap.BufferWidth())*4;
    check(pitch64<=UINT32_MAX&&footprint(cap.MaxBufferSize(),width,height,static_cast<UINT>(pitch64)),L"Invalid native capture footprint.");
    const UINT pitch=static_cast<UINT>(pitch64);
    GUID guid{};hr(CoCreateGuid(&guid),L"Generate resource names");wchar_t gs[40]{};check(StringFromGUID2(guid,gs,40)>0,L"Format resource names");
    std::wstring base=L"Local\\FGSurgeBridge-"+std::wstring(gs)+L"-";
    Offer o{};o.h=make<Offer>(offer);o.width=width;o.height=height;o.pitch=pitch;o.source_pid=target;
    o.capacity=cap.MaxBufferSize();o.qpc_frequency=frequency.QuadPart;
    auto name=[&](UINT i){std::wstring n=base+std::to_wstring(i);check(n.size()<96,L"Resource name too long.");
        for(size_t j=0;j<n.size();j++)o.names[i][j]=static_cast<std::uint16_t>(n[j]);return n;};
    D3D12_HEAP_PROPERTIES heap{};heap.Type=D3D12_HEAP_TYPE_DEFAULT;heap.CreationNodeMask=heap.VisibleNodeMask=1;
    D3D12_RESOURCE_DESC bd{};bd.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;bd.Width=o.capacity;bd.Height=1;bd.DepthOrArraySize=1;bd.MipLevels=1;bd.SampleDesc.Count=1;bd.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    auto ai=device->GetResourceAllocationInfo(0,1,&bd);check(ai.SizeInBytes!=UINT64_MAX&&ai.SizeInBytes>=o.capacity,L"Invalid GPU allocation.");
    o.allocation=ai.SizeInBytes;HANDLE raw[slots]{};UINT64 alloc[slots]{};
    for(UINT i=0;i<slots;i++){
        hr(device->CreateCommittedResource(&heap,D3D12_HEAP_FLAG_SHARED,&bd,D3D12_RESOURCE_STATE_COMMON,nullptr,IID_PPV_ARGS(&buffers[i])),L"Create shared capture buffer");
        auto n=name(i);hr(device->CreateSharedHandle(buffers[i].Get(),nullptr,GENERIC_ALL,n.c_str(),&handles[i].h),L"Share capture buffer");
        raw[i]=handles[i].h;alloc[i]=o.allocation;
    }
    hr(device->CreateFence(0,D3D12_FENCE_FLAG_SHARED,IID_PPV_ARGS(&ready)),L"Create ready fence");
    hr(device->CreateFence(0,D3D12_FENCE_FLAG_SHARED,IID_PPV_ARGS(&release)),L"Create release fence");
    auto rn=name(slots),ln=name(slots+1);
    hr(device->CreateSharedHandle(ready.Get(),nullptr,GENERIC_ALL,rn.c_str(),&handles[slots].h),L"Share ready fence");
    hr(device->CreateSharedHandle(release.Get(),nullptr,GENERIC_ALL,ln.c_str(),&handles[slots+1].h),L"Share release fence");
    if(!cap.BindD3D12Buffers(raw,alloc,o.capacity,handles[slots].h,error))throw Error{L"NvFBC CUDA interop: "+error};
    // Receiver must open buffers/fences on the exact adapter and explicitly accept.
    send(pipe.h,o);check(receive<Accept>(pipe.h,accept).accepted==1,L"Receiver refused native capture layout.");
    if(!cap.EnterProducerThread(error))throw Error{error};
    std::array<UINT64,slots> busy{};UINT64 seq=0,reported=0;ULONGLONG progress=GetTickCount64(),report=progress;
    say(L"NvFBC CUDA transport active. This is not proof of Surge synthesis.");
    while(!stop.load()){
        check(WaitForSingleObject(peerProcess.h,0)==WAIT_TIMEOUT,L"Receiver exited.");
        auto retired=release->GetCompletedValue();
        check(retired!=UINT64_MAX&&retired<=seq,L"Invalid receiver release timeline or device loss.");
        UINT slot=static_cast<UINT>(seq%slots);
        if(busy[slot]>retired){
            check(GetTickCount64()-progress<2000,L"Receiver did not release a capture slot.");Sleep(1);continue;
        }
        LARGE_INTEGER qpc{};
        const auto g=cap.GrabToSlot(slot,seq+1,qpc,error,true);
        if(g==NvFbcGrabResult::Timeout){Sleep(1);continue;}
        if(g!=NvFbcGrabResult::Frame)throw Error{L"NvFBC stopped (protected source, recreate, or fatal): "+error};
        check(cap.SourceWidth()==width&&cap.SourceHeight()==height&&std::uint64_t(cap.BufferWidth())*4==pitch&&cap.LastSourcePid()==target,L"Source or native footprint changed; restart required.");
        ++seq;busy[slot]=seq;progress=GetTickCount64();
        send(pipe.h,Frame{make<Frame>(frame),slot,target,seq,static_cast<UINT64>(qpc.QuadPart)});
        if(progress-report>=1000){
            say(L"NvFBC frames sent: "+std::to_wstring(seq)+L" | Released: "+std::to_wstring(retired)+L" | Capture rate: "+std::to_wstring((seq-reported)*1000/(progress-report))+L" fps. No synthesis confirmation.");
            report=progress;reported=seq;
        }
    }
    say(L"Stopped. No alternative capture backend used.");
}
HWND targetEdit{},peerEdit{},statusText{},startButton{},stopButton{};HFONT font{};HBRUSH dark{},editBrush{};std::thread worker;bool closing=false;
DWORD pidFrom(HWND h){wchar_t text[32]{};GetWindowTextW(h,text,32);wchar_t* end=nullptr;auto n=wcstoull(text,&end,10);
    if(!n||n>MAXDWORD||!end||*end)return 0;return static_cast<DWORD>(n);}
HWND control(HWND w,const wchar_t* cls,const wchar_t* txt,DWORD style,int x,int y,int a,int b,UINT id=0){
    auto c=CreateWindowExW(0,cls,txt,WS_CHILD|WS_VISIBLE|style,x,y,a,b,w,reinterpret_cast<HMENU>(static_cast<UINT_PTR>(id)),GetModuleHandleW(nullptr),nullptr);
    SendMessageW(c,WM_SETFONT,reinterpret_cast<WPARAM>(font),TRUE);return c;
}
LRESULT CALLBACK proc(HWND w,UINT msg,WPARAM wp,LPARAM lp){
    switch(msg){
    case WM_CREATE:
        font=CreateFontW(-17,0,0,0,FW_NORMAL,FALSE,FALSE,FALSE,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");
        dark=CreateSolidBrush(RGB(25,27,33));editBrush=CreateSolidBrush(RGB(43,46,54));
        control(w,L"STATIC",L"FG / SurgeBridge - NvFBC CUDA only",0,20,18,530,27);
        control(w,L"STATIC",L"Source process ID (offline test)",0,20,60,280,26);
        targetEdit=control(w,L"EDIT",L"",WS_BORDER|ES_NUMBER,310,58,230,30);
        control(w,L"STATIC",L"Compatible receiver process ID",0,20,100,280,26);
        peerEdit=control(w,L"EDIT",L"",WS_BORDER|ES_NUMBER,310,98,230,30);
        startButton=control(w,L"BUTTON",L"Connect / Start",BS_PUSHBUTTON,20,146,250,36,1);
        stopButton=control(w,L"BUTTON",L"Stop",BS_PUSHBUTTON,290,146,250,36,2);EnableWindow(stopButton,FALSE);
        statusText=control(w,L"STATIC",L"",SS_LEFT,20,203,520,110);
        control(w,L"STATIC",L"Transport prototype. Stock DraFG has no receiver for this interface.",0,20,325,530,48);
        SetTimer(w,1,100,nullptr);return 0;
    case WM_CTLCOLORSTATIC:case WM_CTLCOLOREDIT:{
        HDC dc=reinterpret_cast<HDC>(wp);SetTextColor(dc,RGB(225,230,238));SetBkColor(dc,msg==WM_CTLCOLOREDIT?RGB(43,46,54):RGB(25,27,33));
        return reinterpret_cast<LRESULT>(msg==WM_CTLCOLOREDIT?editBrush:dark);}
    case WM_ERASEBKGND:{RECT rc{};GetClientRect(w,&rc);FillRect(reinterpret_cast<HDC>(wp),&rc,dark);return 1;}
    case WM_COMMAND:
        if(LOWORD(wp)==1&&!running.load()&&!closing){
            DWORD t=pidFrom(targetEdit),p=pidFrom(peerEdit);
            if(!t||!p||p==t||p==GetCurrentProcessId()||t==GetCurrentProcessId()){say(L"Enter different valid source and receiver process IDs.");return 0;}
            if(worker.joinable())worker.join();stop=false;running=true;
            EnableWindow(startButton,FALSE);EnableWindow(stopButton,TRUE);EnableWindow(targetEdit,FALSE);EnableWindow(peerEdit,FALSE);
            worker=std::thread([t,p](){try{run(t,p);}catch(const Error& e){say(e.text);}catch(...){say(L"Unexpected transport error. Capture stopped.");}running=false;});
        }else if(LOWORD(wp)==2){stop=true;say(L"Stopping capture...");}return 0;
    case WM_TIMER:{
        {std::lock_guard<std::mutex> l(statusMutex);SetWindowTextW(statusText,status.c_str());}
        if(!running.load()){if(worker.joinable())worker.join();if(closing){DestroyWindow(w);return 0;}
            EnableWindow(startButton,TRUE);EnableWindow(stopButton,FALSE);EnableWindow(targetEdit,TRUE);EnableWindow(peerEdit,TRUE);}return 0;}
    case WM_CLOSE:closing=true;stop=true;if(!running.load()){if(worker.joinable())worker.join();DestroyWindow(w);}return 0;
    case WM_DESTROY:KillTimer(w,1);DeleteObject(font);DeleteObject(dark);DeleteObject(editBrush);PostQuitMessage(0);return 0;
    }return DefWindowProcW(w,msg,wp,lp);
}
}
int WINAPI wWinMain(HINSTANCE inst,HINSTANCE,LPWSTR args,int show){
    if(args&&wcscmp(args,L"--self-test")==0){
        Hello h{make<Hello>(hello),1,2};if(!valid(h,hello)||valid(h,reply)||!footprint(4096,16,16,64)||footprint(100,16,16,64))return 1;
        h.h.ver++;return valid(h,hello)?2:0;
    }
    WNDCLASSW wc{};wc.lpfnWndProc=proc;wc.hInstance=inst;wc.lpszClassName=L"FGSurgeBridge";wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    if(!RegisterClassW(&wc))return 1;HWND w=CreateWindowExW(0,wc.lpszClassName,L"FG SurgeBridge",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,CW_USEDEFAULT,CW_USEDEFAULT,580,425,nullptr,nullptr,inst,nullptr);
    if(!w)return 1;ShowWindow(w,show);MSG m{};while(GetMessageW(&m,nullptr,0,0)>0){TranslateMessage(&m);DispatchMessageW(&m);}return 0;
}
