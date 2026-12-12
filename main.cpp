#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <dwmapi.h>
#include "camera.h"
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

HWND game{};
HANDLE inputWake{};
std::atomic<Counts> mouseCounts{};
std::atomic<double> lastMotion{};
std::atomic<long long> blank{},period{};
long long frequency{};
void updateTiming(){
    DWM_TIMING_INFO ti{};
    ti.cbSize=sizeof(ti);
    if(SUCCEEDED(DwmGetCompositionTimingInfo(nullptr,&ti)) && ti.qpcRefreshPeriod && ti.qpcVBlank){
        period=ti.qpcRefreshPeriod;
        blank=ti.qpcVBlank;
    }else period=0;
}
double leadTime(double step){
    LARGE_INTEGER tick{};
    QueryPerformanceCounter(&tick);
    auto span=period.load(),phase=blank.load();
    if(span>0 && phase>0 && frequency>0 && std::abs(tick.QuadPart-phase)<frequency){
        auto elapsed=((tick.QuadPart-phase)%span+span)%span;
        return std::min(.003,double(span-elapsed)/frequency);
    }
    return std::min(.003,step*.5);
}
// Single producer. Only the published slot may be claimed by the renderer.
// The producer owns a spare and may replace an unclaimed frame without queuing.
struct Pump {
    Capture& cap;
    double stamp[3]{};
    Counts counts[3]{};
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
                    counts[slot]=mouseCounts.load();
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
void run(HWND ui,HWND overlay,DWORD pid,int target,Options opt){
    try{
        Capture cap;
        cap.open(pid);
        Display display;
        display.init(cap);
        Flow flow;
        flow.init(cap);
        if(opt.interactive) flow.enableInteractive();
        Counts initial=mouseCounts.load();
        double initialTime=clockSec();
        display.attach(overlay,cap);
        Pump pump(cap);
        Pacing pace(target);
        Counts base=initial,prev=initial;
        MouseClock mouse;
        mouse.shown=base;
        auto wantsMouse=[&]{
            return opt.mouse && mouse.pending(mouseCounts.load()) && GetForegroundWindow()==game;
        };
        int current=0,output=0,real=0,generated=0;
        double lastReport=clockSec(),totalDelay=0; int samples=0;
        auto showReal=[&]{
            auto& src=display.raw[current];
            check(cuStreamWaitEvent(flow.stream,cap.ready[current],0));
            flow.convert(src.ptr);
            bool active=opt.continuous && pace.interval>0 && pace.interval<=.05 &&
                        clockSec()-lastMotion.load()<.100 && GetForegroundWindow()==game;
            if(active){
                // Keep the source untouched for future predictions. The view of
                // this capture gets the same outstanding mouse rotation as them.
                flow.estimate();
                flow.track(correction(prev,base,base,opt.sens,0,0));
                auto& dst=display.synthetic[output^=1];
                auto dest=dst.map(flow.stream);
                Counts live=mouseCounts.load();
                auto c=correction(prev,base,live,opt.sens,0,0);
                flow.generate(src.ptr,dest,0,opt,c);
                dst.release(flow.stream);
                totalDelay+=clockSec()-pace.anchor;
                ++samples;
                display.present(dst,true);
                mouse.shown=live;
                ++real;
                return;
            }
            if(flow.tracked) flow.resetTracking();
            src.release(flow.stream);
            if(pace.anchor>0){totalDelay+=clockSec()-pace.anchor; ++samples;}
            display.present(src,false);
            ++real;
            // Submit flow before CUDA waits for the real frame draw to retire.
            if(pace.interval>0) flow.estimate();
            // Keep the new pointer for CUDA predictions and future capture.
            cap.color[current]=src.map(flow.stream);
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
            bool input=wantsMouse();
            double wake=pace.wakeTime(fresh);
            if(input && !fresh) wake=std::min(wake,mouse.due(pace.deadline,pace.step));
            double left=wake-now;
            if(left>0){
                // A real frame can take the next slot early, once per slot.
                bool interruptible=!fresh;
                if(timer && left>.00025){
                    LARGE_INTEGER due{};
                    due.QuadPart=-LONGLONG((left-.00012)*1e7);
                    if(SetWaitableTimer(timer,&due,0,nullptr,nullptr,FALSE)){
                        HANDLE waits[]={timer,pump.wake.h,inputWake};
                        WaitForMultipleObjects(interruptible?(opt.mouse&&!input?3:2):1,waits,FALSE,20);
                    }
                }else YieldProcessor();
                continue;
            }
            if(!(pump.mailbox.load()&4)&&!pace.fraction(now)&&!input){
                HANDLE events[]={pump.wake.h,inputWake};
                WaitForMultipleObjects(opt.mouse?2:1,events,FALSE,10);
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
                prev=base; base=pump.counts[current];
                mouse.shown=base;
                mouse.settle=false;
                pace.accept(pump.stamp[current]);
                showReal();
            }else{
                auto& dst=display.synthetic[output^=1];
                auto dest=dst.map(flow.stream);
                if((pump.mailbox.load()&4) && !wantsMouse()) continue;
                float amount=pace.fraction(clockSec());
                bool direct=wantsMouse();
                if(!amount && !direct) continue;
                Counts live=base;
                double lead=0;
                Correction c{};
                if(opt.mouse && GetForegroundWindow()==game){
                    double t=clockSec();
                    live=mouseCounts.load();
                    lead=(!opt.interactive && !opt.continuous && amount>0 && t-lastMotion.load()<.002)?leadTime(pace.step):0;
                    c=correction(prev,base,live,opt.sens,t-(pace.anchor?pace.anchor:initialTime),lead);
                }
                flow.generate(cap.color[current],dest,amount,opt,c);
                dst.release(flow.stream);
                // Finish an in-flight mouse update even if capture completed meanwhile.
                if((pump.mailbox.load()&4) && !direct) continue;
                display.present(dst,true);
                if(opt.mouse){
                    if(direct && mouse.lastDraw<0 && now<pace.deadline)
                        pace.deadline=now;
                    mouse.sent(live,now,lead>0 && (live.x!=base.x || live.y!=base.y));
                }
                ++generated;
            }
            admitted=false;
            pace.advance(now,isReal);
        }
    }catch(const std::exception& ex){failure=ex.what();}
    PostMessageW(ui,finished,0,0);
}

HWND picker,fps,button,stats,overlay;
std::thread render;
bool closing=false;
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
bool inputActive=false;
void unregisterInput(){
    if(inputActive){
        RAWINPUTDEVICE device{1,2,RIDEV_REMOVE,nullptr};
        RegisterRawInputDevices(&device,1,sizeof(device));
        inputActive=false;
    }
}
void toggle(HWND ui){
    if(render.joinable()){stop=true;return;}
    auto i=SendMessageW(picker,CB_GETCURSEL,0,0);
    game=(HWND)SendMessageW(picker,CB_GETITEMDATA,i,0);
    DWORD pid=0;
    GetWindowThreadProcessId(game,&pid);
    UINT target=GetDlgItemInt(ui,11,nullptr,FALSE);
    if(!pid||target<30||target>1000){
        MessageBoxW(ui,L"Select a window and enter 30 to 1000 FPS.",L"FG",MB_OK);
        return;
    }
    Options opt;
    auto on=[&](int id){return IsDlgButtonChecked(ui,id)==BST_CHECKED;};
    opt.mouse=on(20);
    opt.interactive=on(29);
    opt.continuous=opt.mouse && on(28);
    opt.mask=(on(21)?1u:0u)|(on(22)?2u:0u)|(on(23)?4u:0u)|(on(23)&&on(24)?8u:0u);
    if(on(27)) opt.mask|=16u;
    opt.radius=int(GetDlgItemInt(ui,26,nullptr,FALSE));
    wchar_t value[40]{},*end=nullptr;
    GetDlgItemTextW(ui,25,value,40);
    for(auto& ch:value) if(ch==L',') ch=L'.';
    opt.sens=wcstof(value,&end);
    if((opt.mouse && (!(opt.sens>0 && opt.sens<=20)||*end)) ||
       (on(22) && (opt.radius<1||opt.radius>150))){
        MessageBoxW(ui,L"Use sensitivity above 0 up to 20 and radius 1 to 150.",L"FG",MB_OK);
        return;
    }
    overlay=CreateWindowExW(WS_EX_TRANSPARENT|WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW|WS_EX_LAYERED,
        L"STATIC",L"",WS_POPUP,0,0,1,1,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr);
    if(!overlay||!SetLayeredWindowAttributes(overlay,0,255,LWA_ALPHA)){
        if(overlay) DestroyWindow(overlay);
        MessageBoxW(ui,L"Overlay creation failed",L"FG",MB_OK);
        return;
    }
    if(opt.mouse){
        RAWINPUTDEVICE device{1,2,RIDEV_INPUTSINK,ui};
        if(!RegisterRawInputDevices(&device,1,sizeof(device))){
            DestroyWindow(overlay);
            MessageBoxW(ui,L"Mouse input unavailable. Disable mouse mode to continue.",L"FG",MB_OK);
            return;
        }
        inputActive=true;
        lastMotion=0;
        mouseCounts.store(Counts{});
        updateTiming();
    }
    for(int id=20;id<=29;++id) EnableWindow(GetDlgItem(ui,id),FALSE);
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
    render=std::thread(run,ui,overlay,pid,target,opt);
}
LRESULT CALLBACK windowProc(HWND w,UINT m,WPARAM a,LPARAM b){
    switch(m){
    case WM_INPUT:{
        if(inputActive && GetForegroundWindow()==game){
            RAWINPUT raw{};
            UINT size=sizeof(raw);
            if(GetRawInputData((HRAWINPUT)b,RID_INPUT,&raw,&size,sizeof(RAWINPUTHEADER))==sizeof(raw)
                && raw.header.dwType==RIM_TYPEMOUSE && !(raw.data.mouse.usFlags&MOUSE_MOVE_ABSOLUTE)){
                auto& d=raw.data.mouse;
                if(d.lLastX||d.lLastY){
                    auto v=mouseCounts.load();
                    v.x+=d.lLastX; v.y+=d.lLastY;
                    mouseCounts.store(v); lastMotion=clockSec(); SetEvent(inputWake);
                }
            }
        }
        return DefWindowProcW(w,m,a,b);}
    case WM_CREATE:{
        LARGE_INTEGER freq{};
        QueryPerformanceFrequency(&freq); frequency=freq.QuadPart;
        auto add=[&](const wchar_t* type,const wchar_t* label,DWORD style,int x,int y,int width,int height,int id){
            HWND child=CreateWindowW(type,label,WS_VISIBLE|WS_CHILD|style,x,y,width,height,w,(HMENU)(INT_PTR)id,GetModuleHandleW(nullptr),nullptr);
            SendMessageW(child,WM_SETFONT,(WPARAM)GetStockObject(DEFAULT_GUI_FONT),TRUE);
            return child;
        };
        add(L"STATIC",L"NvFBC PID   /   CUDA   /   NVOFA 4 x 4 FAST",0,16,15,360,20,0);
        picker=add(L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL,16,42,300,340,10);
        add(L"BUTTON",L"Refresh",0,325,40,76,25,12);
        add(L"STATIC",L"Dynamic target FPS",0,16,88,123,24,0);
        fps=add(L"EDIT",L"320",ES_NUMBER|WS_BORDER|ES_CENTER,146,84,70,24,11);
        button=add(L"BUTTON",L"Start",0,249,78,152,34,13);
        auto checkBox=[&](const wchar_t* label,int x,int y,int width,int id,bool initial){
            add(L"BUTTON",label,BS_AUTOCHECKBOX|WS_TABSTOP,x,y,width,22,id);
            CheckDlgButton(w,id,initial?BST_CHECKED:BST_UNCHECKED);
        };
        checkBox(L"Raw mouse input (CS2)",16,125,206,20,true);
        add(L"STATIC",L"Sensitivity",0,237,129,82,20,0);
        add(L"EDIT",L"1.5",ES_CENTER|WS_BORDER|WS_TABSTOP,324,124,76,24,25);
        checkBox(L"Continuous camera (correct incoming frames)",16,157,385,28,true);
        checkBox(L"HUD",16,192,78,21,true);
        checkBox(L"Crosshair",101,192,114,22,true);
        add(L"STATIC",L"Radius (px)",0,237,196,85,22,0);
        add(L"EDIT",L"20",ES_NUMBER|ES_CENTER|WS_BORDER|WS_TABSTOP,324,191,76,24,26);
        checkBox(L"Gun and hands",16,222,175,23,true);
        checkBox(L"Left-handed view",237,222,160,24,false);
        checkBox(L"Lock full regions (also holds background still)",16,252,380,27,false);
        checkBox(L"V6 interactive prediction (off uses V5)",16,280,380,29,true);
        add(L"STATIC",L"Stop before changing settings. Radius scales from 1080p.",0,16,312,390,22,0);
        stats=add(L"STATIC",L"Ready",0,16,344,390,24,0);
        add(L"STATIC",RegisterHotKey(w,1,MOD_NOREPEAT,VK_F8)?L"F8   Start / stop":L"F8 unavailable. Use Start / Stop.",0,16,372,370,22,0);
        refresh();
        return 0;}
    case WM_COMMAND:
        if(LOWORD(a)==12) refresh();
        if(LOWORD(a)==13) toggle(w);
        return 0;
    case WM_HOTKEY: toggle(w);return 0;
    case WM_TIMER:{
        if(!readyToShow){SetWindowTextW(stats,L"Starting capture and CUDA...");return 0;}
        if(inputActive) updateTiming();
        follow();
        auto s=std::to_wstring(realRate.load())+L" real   +   "+std::to_wstring(generatedRate.load())+L" gen FPS  |  Grab to submit "+std::to_wstring(submitUs.load())+L" us";
        SetWindowTextW(stats,s.c_str());
        return 0;}
    case finished:
        KillTimer(w,1);
        render.join();
        unregisterInput();
        for(int id=20;id<=29;++id) EnableWindow(GetDlgItem(w,id),TRUE);
        DestroyWindow(overlay);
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
    Event motionEvent; inputWake=motionEvent.h;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    WNDCLASSW wc{};
    wc.lpfnWndProc=windowProc;
    wc.hInstance=instance;
    wc.lpszClassName=L"FGDynamic";
    wc.hCursor=LoadCursor(nullptr,IDC_ARROW);
    wc.hbrBackground=(HBRUSH)(COLOR_BTNFACE+1);
    RegisterClassW(&wc);
    HWND ui=CreateWindowW(wc.lpszClassName,L"FG  |  Dynamic V6",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,
        CW_USEDEFAULT,CW_USEDEFAULT,436,450,nullptr,nullptr,instance,nullptr);
    if(!ui) return 1;
    ShowWindow(ui,show);
    MSG msg;
    while(GetMessageW(&msg,nullptr,0,0)>0){TranslateMessage(&msg);DispatchMessageW(&msg);}
    return 0;
}
