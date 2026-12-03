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
// UI adapted from FG RTX2060 Dynamic: matching colors, layout and owner-drawn controls.
constexpr COLORREF kUiBackground=RGB(18,21,30),kUiInput=RGB(32,37,49),kUiText=RGB(234,241,251),kUiMuted=RGB(159,172,193);
enum : UINT {IDC_TARGET=100,IDC_REFRESH=101,IDC_START=102,IDC_STOP=103,IDC_MULTIPLIER=107,IDC_DYNAMIC_TARGET=108,IDC_RECEIVER=110};
HWND targetEdit{},peerEdit{},statusText{},startButton{},stopButton{},refreshButton{};HFONT font{};HBRUSH dark{},editBrush{};std::thread worker;bool closing=false;
DWORD selectedPid(HWND h){
    LRESULT i=SendMessageW(h,CB_GETCURSEL,0,0);if(i==CB_ERR)return 0;
    auto p=SendMessageW(h,CB_GETITEMDATA,i,0);return p==CB_ERR?0:static_cast<DWORD>(p);
}
void refresh(){
    auto t=selectedPid(targetEdit),p=selectedPid(peerEdit);
    SendMessageW(targetEdit,CB_RESETCONTENT,0,0);SendMessageW(peerEdit,CB_RESETCONTENT,0,0);
    EnumWindows([](HWND h,LPARAM)->BOOL{
        if(!IsWindowVisible(h))return TRUE;
        DWORD pid{};GetWindowThreadProcessId(h,&pid);
        if(!pid||pid==GetCurrentProcessId())return TRUE;
        wchar_t title[512]{};GetWindowTextW(h,title,512);if(!title[0])return TRUE;
        std::wstring entry=std::wstring(title)+L"  [PID "+std::to_wstring(pid)+L"]";
        for(HWND combo:{targetEdit,peerEdit}){
            auto i=SendMessageW(combo,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(entry.c_str()));
            if(i>=0)SendMessageW(combo,CB_SETITEMDATA,i,pid);
        }
        return TRUE;
    },0);
    for(HWND combo:{targetEdit,peerEdit}){
        DWORD want=combo==targetEdit?t:p;
        for(LRESULT i=0;i<SendMessageW(combo,CB_GETCOUNT,0,0);++i)
            if(want&&static_cast<DWORD>(SendMessageW(combo,CB_GETITEMDATA,i,0))==want){SendMessageW(combo,CB_SETCURSEL,i,0);break;}
    }
}
HWND control(HWND w,const wchar_t* cls,const wchar_t* txt,DWORD style,int x,int y,int a,int b,UINT id=0){
    auto c=CreateWindowExW(0,cls,txt,WS_CHILD|WS_VISIBLE|style,x,y,a,b,w,reinterpret_cast<HMENU>(static_cast<UINT_PTR>(id)),GetModuleHandleW(nullptr),nullptr);
    SendMessageW(c,WM_SETFONT,reinterpret_cast<WPARAM>(font),TRUE);return c;
}
void enableInputs(bool idle){
    EnableWindow(startButton,idle);EnableWindow(stopButton,!idle);EnableWindow(targetEdit,idle);
    EnableWindow(peerEdit,idle);EnableWindow(refreshButton,idle);
}
LRESULT CALLBACK proc(HWND w,UINT msg,WPARAM wp,LPARAM lp){
    switch(msg){
    case WM_CREATE:{
        font=CreateFontW(-18,0,0,0,FW_MEDIUM,FALSE,FALSE,FALSE,DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,DEFAULT_PITCH|FF_DONTCARE,L"Segoe UI");
        dark=CreateSolidBrush(kUiBackground);editBrush=CreateSolidBrush(kUiInput);
        constexpr DWORD combo=CBS_DROPDOWNLIST|CBS_OWNERDRAWFIXED|CBS_HASSTRINGS|WS_VSCROLL|WS_TABSTOP;
        control(w,L"STATIC",L"Game (offline test)",0,18,17,260,22);
        targetEdit=control(w,L"COMBOBOX",L"",combo,18,42,419,260,IDC_TARGET);
        refreshButton=control(w,L"BUTTON",L"Refresh",BS_OWNERDRAW|WS_TABSTOP,450,42,110,34,IDC_REFRESH);
        control(w,L"STATIC",L"Multiplier",0,18,90,150,22);
        auto multiplier=control(w,L"COMBOBOX",L"",combo,18,115,153,220,IDC_MULTIPLIER);
        for(const wchar_t* item:{L"Off",L"2x",L"3x",L"4x",L"5x",L"6x",L"Dynamic"})SendMessageW(multiplier,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(item));
        SendMessageW(multiplier,CB_SETCURSEL,0,0);EnableWindow(multiplier,FALSE);
        control(w,L"STATIC",L"Dynamic target (receiver required)",0,197,90,363,22);
        auto dynamic=control(w,L"EDIT",L"320",WS_BORDER|ES_NUMBER,197,115,155,32,IDC_DYNAMIC_TARGET);EnableWindow(dynamic,FALSE);
        control(w,L"STATIC",L"Compatible receiver (not stock DraFG)",0,18,157,542,22);
        peerEdit=control(w,L"COMBOBOX",L"",combo,18,182,542,260,IDC_RECEIVER);
        startButton=control(w,L"BUTTON",L"Start",BS_OWNERDRAW|WS_TABSTOP,18,230,263,34,IDC_START);
        stopButton=control(w,L"BUTTON",L"Stop",BS_OWNERDRAW|WS_TABSTOP,297,230,263,34,IDC_STOP);EnableWindow(stopButton,FALSE);
        control(w,L"STATIC",L"Status / error",0,18,278,542,24);
        statusText=control(w,L"EDIT",L"",WS_BORDER|WS_VSCROLL|ES_MULTILINE|ES_AUTOVSCROLL|ES_READONLY,18,306,542,98);
        refresh();SetTimer(w,1,100,nullptr);return 0;}
    case WM_CTLCOLORSTATIC:case WM_CTLCOLOREDIT:case WM_CTLCOLORLISTBOX:{
        HDC dc=reinterpret_cast<HDC>(wp);SetTextColor(dc,kUiText);
        bool input=msg!=WM_CTLCOLORSTATIC||reinterpret_cast<HWND>(lp)==statusText;
        SetBkColor(dc,input?kUiInput:kUiBackground);return reinterpret_cast<LRESULT>(input?editBrush:dark);}
    case WM_MEASUREITEM:{auto* mi=reinterpret_cast<MEASUREITEMSTRUCT*>(lp);
        if(mi&&(mi->CtlID==IDC_TARGET||mi->CtlID==IDC_RECEIVER||mi->CtlID==IDC_MULTIPLIER)){mi->itemHeight=30;return TRUE;}break;}
    case WM_DRAWITEM:{
        auto* di=reinterpret_cast<DRAWITEMSTRUCT*>(lp);if(!di)return FALSE;
        const UINT id=di->CtlID;HDC dc=di->hDC;RECT rc=di->rcItem;SetBkMode(dc,TRANSPARENT);
        const bool disabled=(di->itemState&ODS_DISABLED)!=0,pressed=(di->itemState&ODS_SELECTED)!=0;
        if(id==IDC_TARGET||id==IDC_RECEIVER||id==IDC_MULTIPLIER){
            HBRUSH fill=CreateSolidBrush(pressed?RGB(49,73,95):kUiInput);FillRect(dc,&rc,fill);DeleteObject(fill);
            if(di->itemID!=UINT(-1)){wchar_t item[620]{};SendMessageW(di->hwndItem,CB_GETLBTEXT,di->itemID,reinterpret_cast<LPARAM>(item));rc.left+=10;rc.right-=8;SetTextColor(dc,disabled?kUiMuted:kUiText);DrawTextW(dc,item,-1,&rc,DT_LEFT|DT_VCENTER|DT_SINGLELINE|DT_END_ELLIPSIS);}return TRUE;
        }
        if(id==IDC_REFRESH||id==IDC_START||id==IDC_STOP){
            const COLORREF base=disabled?RGB(47,52,62):pressed?RGB(40,116,153):id==IDC_START?RGB(35,150,190):RGB(47,60,78);
            FillRect(dc,&rc,dark);HBRUSH brush=CreateSolidBrush(base);HPEN pen=CreatePen(PS_SOLID,1,disabled?RGB(63,68,79):RGB(73,118,145));
            auto oldBrush=SelectObject(dc,brush);auto oldPen=SelectObject(dc,pen);RoundRect(dc,rc.left+1,rc.top+1,rc.right-1,rc.bottom-1,11,11);
            SelectObject(dc,oldPen);SelectObject(dc,oldBrush);DeleteObject(brush);DeleteObject(pen);SetTextColor(dc,disabled?kUiMuted:RGB(248,252,255));
            DrawTextW(dc,id==IDC_REFRESH?L"Refresh":id==IDC_START?L"Start":L"Stop",-1,&rc,DT_CENTER|DT_VCENTER|DT_SINGLELINE);return TRUE;
        }break;}
    case WM_ERASEBKGND:{RECT rc{};GetClientRect(w,&rc);FillRect(reinterpret_cast<HDC>(wp),&rc,dark);return 1;}
    case WM_COMMAND:
        if(LOWORD(wp)==IDC_REFRESH&&!running.load()){refresh();return 0;}
        if(LOWORD(wp)==IDC_START&&!running.load()&&!closing){
            DWORD t=selectedPid(targetEdit),p=selectedPid(peerEdit);
            if(!t||!p||p==t){say(L"Select different game and compatible receiver windows. Stock DraFG has no receiver.");return 0;}
            if(worker.joinable())worker.join();stop=false;running=true;enableInputs(false);
            worker=std::thread([t,p](){try{run(t,p);}catch(const Error& e){say(e.text);}catch(...){say(L"Unexpected transport error. Capture stopped.");}running=false;});
        }else if(LOWORD(wp)==IDC_STOP){stop=true;say(L"Stopping capture...");}return 0;
    case WM_TIMER:{
        {std::lock_guard<std::mutex> l(statusMutex);wchar_t old[2048]{};GetWindowTextW(statusText,old,2048);if(status!=old)SetWindowTextW(statusText,status.c_str());}
        if(!running.load()){if(worker.joinable())worker.join();if(closing){DestroyWindow(w);return 0;}enableInputs(true);}return 0;}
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
    if(!RegisterClassW(&wc))return 1;HWND w=CreateWindowExW(0,wc.lpszClassName,L"FG SurgeBridge",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,CW_USEDEFAULT,CW_USEDEFAULT,600,465,nullptr,nullptr,inst,nullptr);
    if(!w)return 1;ShowWindow(w,show);MSG m{};while(GetMessageW(&m,nullptr,0,0)>0){TranslateMessage(&m);DispatchMessageW(&m);}return 0;
}
