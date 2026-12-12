#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_6.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cuda.h>
#include <cudaD3D11.h>
#include <atomic>
#include <chrono>
#include <stdexcept>
#include <string>
#include <thread>
#include <fstream>
#include "pacing.h"

void check(CUresult r){
    if(r==CUDA_SUCCESS) return;
    const char* name=nullptr;
    cuGetErrorName(r,&name);
    throw std::runtime_error(name?name:"CUDA failure");
}
#include "capture.h"
#include "flow.h"
#include "profile.h"
#include "display.h"

double clockSec(){
    using namespace std::chrono;
    return duration<double>(steady_clock::now().time_since_epoch()).count();
}
struct Event {
    HANDLE h=CreateEventW(nullptr,FALSE,FALSE,nullptr);
    Event(){if(!h) throw std::runtime_error("Event creation failed");}
    ~Event(){CloseHandle(h);}
};

// Single producer. Only the published slot may be claimed by the renderer.
// The producer owns a spare and may replace an unclaimed frame without queuing.
struct Pump {
    Capture& cap;
    double stamp[3]{};
    std::atomic<int> mailbox{2};
    std::atomic<bool> done{},failed{};
    std::string error;
    Event wake;
    std::thread worker;
    CUevent reusable[3]{};
    explicit Pump(Capture& c):cap(c){}
    void start(){
        for(auto& e:reusable) check(cuEventCreate(&e,CU_EVENT_DISABLE_TIMING|CU_EVENT_BLOCKING_SYNC));
        worker=std::thread([this]{
            SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
            bool pushed=false;
            try{
                check(cuCtxPushCurrent(cap.ctx));
                pushed=true;
                int slot=1;
                while(!done){
                    // A dropped, unclaimed capture may still be in flight.
                    check(cuEventSynchronize(cap.ready[slot]));
                    check(cuEventSynchronize(reusable[slot]));
                    cap.grab(slot);
                    stamp[slot]=clockSec();
                    slot=mailbox.exchange(slot|4)&3;
                    SetEvent(wake.h);
                }
            }catch(const std::exception& ex){
                error=ex.what();
                failed=true;
                SetEvent(wake.h);
            }
            if(pushed){CUcontext old;cuCtxPopCurrent(&old);}
        });
    }
    ~Pump(){
        done=true;
        if(worker.joinable()) worker.join();
        for(auto e:reusable) if(e) cuEventDestroy(e);
    }
};

std::atomic<bool> stop{},readyToShow{};
std::atomic<int> realRate{},generatedRate{},submitUs{};
std::string failure;
constexpr UINT finished=WM_APP+1;
void run(HWND ui,HWND overlay,DWORD pid,int target,bool local,int mode,int fov){
    try{
        Capture cap;
        cap.open(pid);
        Display display;
        display.init(cap);
        Global flow; flow.local=local;
        flow.init(cap,mode,fov);
        display.attach(overlay,cap);
        Pump pump(cap);
        Pacing pace(target);
        int current=0,output=0,real=0,generated=0;
        double lastReport=clockSec(),totalDelay=0; int samples=0;
        auto showReal=[&]{
            auto& src=display.raw[current];
            check(cuStreamWaitEvent(flow.stream,cap.ready[current],0));
            flow.convert(src.ptr);
            src.release(flow.stream);
            if(pace.anchor>0){totalDelay+=clockSec()-pace.anchor; ++samples;}
            display.present(src,false);
            ++real;
            // Submit global search before CUDA waits for the real frame draw to retire.
            if(pace.interval>0) flow.estimate(); else flow.valid=0;
            // Keep the new pointer for CUDA predictions and future capture.
            // Let D3D retirement and camera estimation overlap where supported.
            cap.color[current]=src.map(flow.remap);
            check(cuEventRecord(flow.mapped,flow.remap));
            check(cuStreamWaitEvent(flow.stream,flow.mapped,0));
        };
        showReal();
        readyToShow=true;
        pump.start();
        SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
        pace.deadline=clockSec()+pace.step;
        HANDLE timer=CreateWaitableTimerExW(nullptr,nullptr,CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,TIMER_ALL_ACCESS);
        struct Close {HANDLE h;~Close(){if(h) CloseHandle(h);}} closer{timer};
        bool admitted=false;
        while(!stop){
            if(pump.failed) throw std::runtime_error(pump.error);
            double now=clockSec();
            if(now-lastReport>=1){
                realRate=int(real/(now-lastReport)+.5);
                generatedRate=int(generated/(now-lastReport)+.5);
                submitUs=samples?int(totalDelay*1e6/samples+.5):0;
                totalDelay=0; samples=0;
                real=generated=0;
                lastReport=now;
            }
            bool fresh=(pump.mailbox.load()&4)!=0;
            double left=pace.wakeTime(fresh)-now;
            if(left>0){
                // Only predictions use the timer.

                if(timer && left>.00025){
                    LARGE_INTEGER due{};
                    due.QuadPart=-LONGLONG((left-.00012)*1e7);
                    if(SetWaitableTimer(timer,&due,0,nullptr,nullptr,FALSE)){
                        HANDLE waits[]={timer,pump.wake.h};
                        WaitForMultipleObjects(2,waits,FALSE,20);
                    }
                }else YieldProcessor();
                continue;
            }
            if(!(pump.mailbox.load()&4)&&!pace.fraction(now)){
                WaitForSingleObject(pump.wake.h,10);
                continue;
            }
            if(!admitted){
                DWORD rc=WaitForSingleObject(display.available,10);
                if(rc==WAIT_TIMEOUT) continue;
                if(rc!=WAIT_OBJECT_0) throw std::runtime_error("DXGI wait failed");
                admitted=true;
            }
            now=clockSec();
            bool isReal=(pump.mailbox.load()&4)!=0;
            if(isReal){
                check(cuEventRecord(pump.reusable[current],flow.stream));
                current=pump.mailbox.exchange(current)&3;
                pace.accept(pump.stamp[current]);
                showReal();
            }else if(float amount=pace.fraction(now)){
                auto& dst=display.synthetic[output^=1];
                auto dest=dst.map(flow.stream);
                if(pump.mailbox.load()&4) continue;
                amount=pace.fraction(clockSec());
                if(!amount) continue;
                POINT pt{};
                RECT box{};
                int mx=-100,my=-100;
                if(mode<=2&&GetCursorPos(&pt)&&GetWindowRect(overlay,&box)&&box.right>box.left&&box.bottom>box.top){
                    mx=(pt.x-box.left)*flow.w/(box.right-box.left);
                    my=(pt.y-box.top)*flow.h/(box.bottom-box.top);
                }
                flow.generate(cap.color[current],dest,amount,mx,my);
                dst.release(flow.stream);
                // Keep DXGI admission when replacing a prediction before Present.
                if(pump.mailbox.load()&4) continue;
                display.present(dst,true);
                ++generated;
            }else continue;
            admitted=false;
            pace.advance(now,isReal);
        }
    }catch(const std::exception& ex){failure=ex.what();}
    PostMessageW(ui,finished,0,0);
}

HWND picker,fps,button,stats,overlay,game;
std::thread render;
bool closing=false;
const wchar_t* modes[]={L"Auto by window title",L"General / 2D scrolling",L"League of Legends / top-down",L"CS2 / 4:3 stretched",L"CS2 / native widescreen",L"3D / custom horizontal FOV"};
int activeMode(HWND ui){
    auto i=SendMessageW(picker,CB_GETCURSEL,0,0);
    wchar_t title[256]{};
    if(i!=CB_ERR)GetWindowTextW((HWND)SendMessageW(picker,CB_GETITEMDATA,i,0),title,256);
    return selectProfile(title,int(SendDlgItemMessageW(ui,15,CB_GETCURSEL,0,0)));
}
void updateMode(HWND ui){
    int m=activeMode(ui);
    EnableWindow(GetDlgItem(ui,14),m<=2);
    EnableWindow(GetDlgItem(ui,16),m==5);
    std::wstring label=std::wstring(L"Active profile: ")+modes[m];
    SetDlgItemTextW(ui,17,label.c_str());
}
void refresh(){
    SendMessageW(picker,CB_RESETCONTENT,0,0);
    EnumWindows([](HWND w,LPARAM)->BOOL{
        wchar_t name[256]{};
        DWORD id=0;
        GetWindowThreadProcessId(w,&id);
        if(id==GetCurrentProcessId()||!IsWindowVisible(w)||!GetWindowTextW(w,name,256)) return TRUE;
        std::wstring title=std::wstring(name)+L"  ["+std::to_wstring(id)+L"]";
        auto i=SendMessageW(picker,CB_ADDSTRING,0,(LPARAM)title.c_str());
        SendMessageW(picker,CB_SETITEMDATA,i,(LPARAM)w);
        return TRUE;
    },0);
    SendMessageW(picker,CB_SETCURSEL,0,0);
}
void follow(){
    RECT r{};
    if(!IsWindow(game)){stop=true;return;}
    if(IsIconic(game)||GetForegroundWindow()!=game||!GetClientRect(game,&r)){
        ShowWindow(overlay,SW_HIDE);
        return;
    }
    POINT p{};
    ClientToScreen(game,&p);
    SetWindowPos(overlay,HWND_TOPMOST,p.x,p.y,r.right,r.bottom,SWP_NOACTIVATE|SWP_SHOWWINDOW);
}
void toggle(HWND ui){
    if(render.joinable()){stop=true;return;}
    auto i=SendMessageW(picker,CB_GETCURSEL,0,0);
    if(i==CB_ERR){MessageBoxW(ui,L"Select a game window.",L"FG",MB_OK);return;}
    int mode=activeMode(ui);
    int fov=GetDlgItemInt(ui,16,nullptr,FALSE);
    if(mode==5&&(fov<50||fov>130)){
        MessageBoxW(ui,L"Enter a horizontal FOV from 50 to 130 degrees.",L"FG",MB_OK);return;
    }
    game=(HWND)SendMessageW(picker,CB_GETITEMDATA,i,0);
    DWORD pid=0;
    GetWindowThreadProcessId(game,&pid);
    UINT target=GetDlgItemInt(ui,11,nullptr,FALSE);
    if(!pid||target<30||target>1000){
        MessageBoxW(ui,L"Select a window and enter 30 to 1000 FPS.",L"FG",MB_OK);
        return;
    }
    overlay=CreateWindowExW(WS_EX_TRANSPARENT|WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW|WS_EX_LAYERED,
        L"STATIC",L"",WS_POPUP,0,0,1,1,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);
    if(!overlay||!SetLayeredWindowAttributes(overlay,0,255,LWA_ALPHA)){
        if(overlay) DestroyWindow(overlay);
        MessageBoxW(ui,L"Overlay creation failed",L"FG",MB_OK);
        return;
    }
    readyToShow=false;
    stop=false;
    failure.clear();
    submitUs=realRate=generatedRate=0;
    EnableWindow(picker,FALSE);
    EnableWindow(fps,FALSE);
    EnableWindow(GetDlgItem(ui,12),FALSE);
    SetWindowTextW(button,L"Stop");
    ShowWindow(game,IsIconic(game)?SW_RESTORE:SW_SHOW);
    SetForegroundWindow(game);
    SetTimer(ui,1,100,nullptr);
    EnableWindow(GetDlgItem(ui,14),FALSE);
    EnableWindow(GetDlgItem(ui,15),FALSE);
    EnableWindow(GetDlgItem(ui,16),FALSE);
    render=std::thread(run,ui,overlay,pid,target,IsDlgButtonChecked(ui,14)==BST_CHECKED,mode,fov);
}
LRESULT CALLBACK windowProc(HWND w,UINT m,WPARAM a,LPARAM b){
    switch(m){
    case WM_CREATE:{
        auto add=[&](const wchar_t* type,const wchar_t* label,DWORD style,int x,int y,int width,int height,int id){
            HWND child=CreateWindowW(type,label,WS_VISIBLE|WS_CHILD|style,x,y,width,height,w,(HMENU)(INT_PTR)id,GetModuleHandleW(nullptr),nullptr);
            SendMessageW(child,WM_SETFONT,(WPARAM)GetStockObject(DEFAULT_GUI_FONT),TRUE);
            return child;
        };
        add(L"STATIC",L"NvFBC PID   /   CUDA   /   Global camera motion",0,16,15,360,20,0);
        picker=add(L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL,16,42,300,340,10);
        add(L"BUTTON",L"Refresh",0,325,40,76,25,12);
        add(L"STATIC",L"Dynamic target FPS",0,16,88,123,24,0);
        fps=add(L"EDIT",L"320",ES_NUMBER|WS_BORDER|ES_CENTER,146,84,70,24,11);
        button=add(L"BUTTON",L"Start",0,249,78,152,34,13);
        add(L"BUTTON",L"Local brightness prediction (experimental)",BS_AUTOCHECKBOX,16,188,390,22,14);
        stats=add(L"STATIC",L"Ready",0,16,131,390,24,0);
        add(L"STATIC",RegisterHotKey(w,1,MOD_NOREPEAT,VK_F8)?L"F8   Start / stop":L"F8 unavailable. Use Start / Stop.",0,16,159,370,22,0);
        HWND profiles=add(L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL,16,225,245,240,15);
        for(auto item:modes) SendMessageW(profiles,CB_ADDSTRING,0,(LPARAM)item);
        SendMessageW(profiles,CB_SETCURSEL,0,0);
        add(L"STATIC",L"Horiz. FOV",0,270,229,77,20,0);
        add(L"EDIT",L"90",ES_NUMBER|WS_BORDER|ES_CENTER,349,225,52,24,16);
        add(L"STATIC",L"",0,16,263,390,24,17);
        refresh();
        updateMode(w);
        return 0;}
    case WM_COMMAND:
        if(LOWORD(a)==12){refresh();updateMode(w);}
        if((LOWORD(a)==10||LOWORD(a)==15)&&HIWORD(a)==CBN_SELCHANGE)updateMode(w);
        if(LOWORD(a)==13) toggle(w);
        return 0;
    case WM_HOTKEY: toggle(w);return 0;
    case WM_TIMER:{
        if(!readyToShow){SetWindowTextW(stats,L"Starting capture and CUDA...");return 0;}
        follow();
        auto s=std::to_wstring(realRate.load())+L" real   +   "+std::to_wstring(generatedRate.load())+L" gen FPS  |  Grab to submit "+std::to_wstring(submitUs.load())+L" us";
        SetWindowTextW(stats,s.c_str());
        return 0;}
    case finished:
        KillTimer(w,1);
        render.join();
        DestroyWindow(overlay);
        EnableWindow(GetDlgItem(w,15),TRUE);
        updateMode(w);
        EnableWindow(picker,TRUE);
        EnableWindow(fps,TRUE);
        EnableWindow(GetDlgItem(w,12),TRUE);
        SetWindowTextW(button,L"Start");
        if(closing) DestroyWindow(w);
        else if(!failure.empty()) MessageBoxA(w,failure.c_str(),"FG stopped",MB_ICONERROR);
        return 0;
    case WM_CLOSE:
        if(render.joinable()){closing=true;stop=true;}
        else DestroyWindow(w);
        return 0;
    case WM_DESTROY: PostQuitMessage(0);return 0;
    }
    return DefWindowProcW(w,m,a,b);
}
int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,PWSTR args,int show){
    if(!wcscmp(args,L"--test")){
        try{compile("vs","vs_5_0");compile("ps","ps_5_0");return 0;}
        catch(const std::exception& ex){std::ofstream("shader-error.txt")<<ex.what();return 1;}
    }
    if(!LoadLibraryExW(L"nvcuda.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32)){
        MessageBoxW(nullptr,L"NVIDIA CUDA driver missing.",L"FG",MB_ICONERROR);
        return 1;
    }
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    WNDCLASSW wc{};
    wc.lpfnWndProc=windowProc;
    wc.hInstance=instance;
    wc.lpszClassName=L"FGDynamic";
    wc.hCursor=LoadCursor(nullptr,IDC_ARROW);
    wc.hbrBackground=(HBRUSH)(COLOR_BTNFACE+1);
    RegisterClassW(&wc);
    HWND ui=CreateWindowW(wc.lpszClassName,L"FG  |  Global V6",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,
        CW_USEDEFAULT,CW_USEDEFAULT,436,341,nullptr,nullptr,instance,nullptr);
    if(!ui) return 1;
    ShowWindow(ui,show);
    MSG msg;
    while(GetMessageW(&msg,nullptr,0,0)>0){TranslateMessage(&msg);DispatchMessageW(&msg);}
    return 0;
}
