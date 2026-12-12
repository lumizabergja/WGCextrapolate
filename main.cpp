#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "autonomous.h"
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
HWND game{};
std::atomic<Counts> mouseCounts{};
std::atomic<double> lastMotion{};
std::atomic<bool> stop{},readyToShow{};
std::atomic<int> realRate{},generatedRate{},imageAgeMs{};
std::string failure;
constexpr UINT finished=WM_APP+1;

// Three disjoint roles: rendering, published, and worker. A published scene
// can be replaced until claimed. A render fence protects its eventual reuse.
struct Updates {
    Capture& cap;
    Flow& flow;
    Flow::Snapshot scene[3];
    std::atomic<int> mailbox{2};
    std::atomic<bool> done{},failed{};
    std::string error;
    std::thread worker;
    CUevent reusable[3]{};
    Updates(Capture& c,Flow& f):cap(c),flow(f){}
    void start(Options opt){
        for(auto& e:reusable) check(cuEventCreate(&e,CU_EVENT_DISABLE_TIMING|CU_EVENT_BLOCKING_SYNC));
        for(auto& s:scene) flow.prepare(s);
        worker=std::thread([this,opt]{
            bool pushed=false;
            try{
                check(cuCtxPushCurrent(cap.ctx));
                pushed=true;
                Counts previous=scene[0].mouse;
                double last=scene[0].stamp;
                flow.convert(cap.color[0]);
                check(cuStreamSynchronize(flow.stream));
                int slot=1;
                while(!done){
                    check(cuEventSynchronize(reusable[slot]));
                    cap.grab(slot);
                    auto& s=scene[slot];
                    s.mouse=mouseCounts.load();
                    s.stamp=clockSec();
                    s.interval=s.stamp-last;
                    s.paired=s.interval>.0005 && s.interval<=.05;
                    if(!s.paired) s.interval=0;
                    check(cuStreamWaitEvent(flow.stream,cap.ready[slot],0));
                    flow.convert(cap.color[slot]);
                    if(s.paired) flow.estimate();
                    if(s.paired && opt.continuous && s.stamp-lastMotion.load()<.1 && GetForegroundWindow()==game)
                        flow.track(correction(previous,s.mouse,s.mouse,opt.sens,0,0));
                    else if(flow.tracked) flow.resetTracking();
                    flow.snapshot(s);
                    previous=s.mouse; last=s.stamp;
                    slot=mailbox.exchange(slot|4)&3;
                }
            }catch(const std::exception& e){error=e.what();failed=true;}
            if(pushed){CUcontext old;cuCtxPopCurrent(&old);}
        });
    }
    ~Updates(){
        done=true;
        if(worker.joinable()) worker.join();
        cuStreamSynchronize(flow.output);
        cuStreamSynchronize(flow.stream);
        for(auto e:reusable) if(e) cuEventDestroy(e);
    }
};

void run(HWND ui,HWND overlay,DWORD pid,int target,Options opt){
    try{
        Capture cap;
        cap.open(pid);
        Display display;
        display.init(cap);
        check(cuEventSynchronize(cap.ready[0]));
        Counts seed=mouseCounts.load();
        double seedTime=clockSec();
        Flow flow;
        flow.init(cap,opt.single);
        display.attach(overlay,cap);
        Updates updates(cap,flow);
        updates.scene[0].mouse=seed;
        updates.scene[0].stamp=seedTime;
        int current=0,index=0,frames=0,corrections=0;
        bool first=true;
        Counts last=seed;
        SceneTime timeline;
        HANDLE timer=CreateWaitableTimerExW(nullptr,nullptr,CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,TIMER_ALL_ACCESS);
        struct Close {HANDLE h;~Close(){if(h)CloseHandle(h);}} closer{timer};
        double report=clockSec();
        OutputClock tick(target,report);
        while(!stop){
            if(updates.failed) throw std::runtime_error(updates.error);
            double left=tick.deadline-clockSec();
            if(left>0){
                if(timer && left>.00025){
                    LARGE_INTEGER due{};
                    due.QuadPart=-LONGLONG((left-.00012)*1e7);
                    if(SetWaitableTimer(timer,&due,0,nullptr,nullptr,FALSE)) WaitForSingleObject(timer,20);
                }else YieldProcessor();
                continue;
            }
            DWORD rc=WaitForSingleObject(display.available,10);
            if(rc==WAIT_TIMEOUT) continue;
            if(rc!=WAIT_OBJECT_0) throw std::runtime_error("DXGI wait failed");
            bool fresh=first;
            if(updates.mailbox.load()&4){
                check(cuEventRecord(updates.reusable[current],flow.output));
                current=updates.mailbox.exchange(current)&3;
                ++corrections;
                fresh=true;
            }
            auto& s=updates.scene[current];
            auto& dst=display.synthetic[index^=1];
            auto dest=dst.map(flow.output);
            double now=clockSec();
            Counts live=mouseCounts.load();
            auto c=correction(s.mouse,fresh?s.mouse:last,live,opt.sens,0,0);
            c.oldX=c.oldY=0;
            if(!opt.mouse || GetForegroundWindow()!=game) c={};
            float dt=timeline.advance(now-s.stamp,s.interval,fresh);
            flow.draw(cap.color[current],dest,s,fresh,dt,opt,c);
            dst.release(flow.output);
            display.present(dst,true);
            last=live;
            ++frames;
            if(first){
                first=false;
                readyToShow=true;
                if(!opt.single)updates.start(opt);
            }
            if(now-report>=1){
                realRate=int(corrections/(now-report)+.5);
                generatedRate=int(frames/(now-report)+.5);
                imageAgeMs=int(std::min(999999.,(now-s.stamp)*1000));
                frames=corrections=0;
                report=now;
            }
            tick.advance(now);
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
    opt.single=on(29);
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

    }
    for(int id=20;id<=29;++id) EnableWindow(GetDlgItem(ui,id),FALSE);
    readyToShow=false;
    stop=false;
    failure.clear();
    imageAgeMs=realRate=generatedRate=0;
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
                    mouseCounts.store(v); lastMotion=clockSec();
                }
            }
        }
        return DefWindowProcW(w,m,a,b);}
    case WM_CREATE:{

        auto add=[&](const wchar_t* type,const wchar_t* label,DWORD style,int x,int y,int width,int height,int id){
            HWND child=CreateWindowW(type,label,WS_VISIBLE|WS_CHILD|style,x,y,width,height,w,(HMENU)(INT_PTR)id,GetModuleHandleW(nullptr),nullptr);
            SendMessageW(child,WM_SETFONT,(WPARAM)GetStockObject(DEFAULT_GUI_FONT),TRUE);
            return child;
        };
        add(L"STATIC",L"NvFBC PID   /   CUDA   /   NVOFA 4 x 4 FAST",0,16,15,360,20,0);
        picker=add(L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL,16,42,300,340,10);
        add(L"BUTTON",L"Refresh",0,325,40,76,25,12);
        add(L"STATIC",L"Output target FPS",0,16,88,123,24,0);
        fps=add(L"EDIT",L"320",ES_NUMBER|WS_BORDER|ES_CENTER,146,84,70,24,11);
        button=add(L"BUTTON",L"Start",0,249,78,152,34,13);
        auto checkBox=[&](const wchar_t* label,int x,int y,int width,int id,bool initial){
            add(L"BUTTON",label,BS_AUTOCHECKBOX|WS_TABSTOP,x,y,width,22,id);
            CheckDlgButton(w,id,initial?BST_CHECKED:BST_UNCHECKED);
        };
        checkBox(L"Raw mouse input (CS2)",16,125,206,20,true);
        add(L"STATIC",L"Sensitivity",0,237,129,82,20,0);
        add(L"EDIT",L"1.5",ES_CENTER|WS_BORDER|WS_TABSTOP,324,124,76,24,25);
        checkBox(L"Track camera during live updates",16,157,385,28,true);
        checkBox(L"HUD",16,192,78,21,true);
        checkBox(L"Crosshair",101,192,114,22,true);
        add(L"STATIC",L"Radius (px)",0,237,196,85,22,0);
        add(L"EDIT",L"20",ES_NUMBER|ES_CENTER|WS_BORDER|WS_TABSTOP,324,191,76,24,26);
        checkBox(L"Gun and hands",16,222,175,23,true);
        checkBox(L"Left-handed view",237,222,160,24,false);
        checkBox(L"Lock full regions (also holds background still)",16,252,380,27,false);
        checkBox(L"Single capture test (no live updates)",16,280,380,29,false);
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

        follow();
        auto s=std::to_wstring(realRate.load())+L" updates/s   |   "+std::to_wstring(generatedRate.load())+L" output FPS   |   Image age "+std::to_wstring(imageAgeMs.load())+L" ms";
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

    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    WNDCLASSW wc{};
    wc.lpfnWndProc=windowProc;
    wc.hInstance=instance;
    wc.lpszClassName=L"FGDynamic";
    wc.hCursor=LoadCursor(nullptr,IDC_ARROW);
    wc.hbrBackground=(HBRUSH)(COLOR_BTNFACE+1);
    RegisterClassW(&wc);
    HWND ui=CreateWindowW(wc.lpszClassName,L"FG  |  Dynamic V7",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,
        CW_USEDEFAULT,CW_USEDEFAULT,436,450,nullptr,nullptr,instance,nullptr);
    if(!ui) return 1;
    ShowWindow(ui,show);
    MSG msg;
    while(GetMessageW(&msg,nullptr,0,0)>0){TranslateMessage(&msg);DispatchMessageW(&msg);}
    return 0;
}
