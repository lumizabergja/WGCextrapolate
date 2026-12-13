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
#include "metrics.h"
#include "gpu_span.h"
#include "gpu_check.h"
#include <cwchar>

double clockSec();
#include "reflex.h"
#include "display.h"
#include "beam.h"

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

struct Timer {
    HANDLE h=CreateWaitableTimerExW(nullptr,nullptr,CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,TIMER_ALL_ACCESS);
    ~Timer(){if(h)CloseHandle(h);}
    // One bounded sleep at a time. Caller always rechecks the capture mailbox.
    void idle(double until,HANDLE wake){
        double left=until-clockSec();
        if(left<=0)return;
        if(h && left>.00016){
            LARGE_INTEGER due{};
            due.QuadPart=-LONGLONG((left-.000075)*1.e7);
            if(SetWaitableTimer(h,&due,0,nullptr,nullptr,FALSE)){
                HANDLE waits[]={wake,h};
                auto rc=WaitForMultipleObjects(2,waits,FALSE,20);
                if(rc==WAIT_FAILED)throw std::runtime_error("Wait for capture failed");
                return;
            }
        }
        YieldProcessor();
    }
};
std::atomic<bool> stop{},readyToShow{};
Published statsData;
std::string failure;
constexpr UINT finished=WM_APP+1;
void run(HWND ui,HWND overlay,HWND gameWindow,DWORD pid,int target,bool local,int mode,int fov,bool protect,bool beamEnabled){
    try{
        Capture cap;
        cap.open(pid);
        Display display;
        display.init(cap);
        Global flow;flow.local=local;flow.protect=protect;
        flow.init(cap,mode,fov);
        display.attach(overlay,cap);
        GpuSpan analysis,pred;
        analysis.init();pred.init();
        Timer timer;
        Pump pump(cap);
        Beam beam;beam.init(gameWindow,beamEnabled,display.flags!=0);
        Pacing pace(beam.target(target));
        auto syncRate=[&](double now){
            double step=1.0/beam.target(target);
            if(pace.step!=step){pace.step=step;pace.deadline=now;pace.nextPrediction=0;pace.remaining=0;}
        };
        Measurements m;
        int current=0,output=0;
        bool admitted=false,guardCounted=false,measuredPair=false;
        bool analysisWanted=false,wasWide=false;
        double currentStamp=clockSec(),preparedStamp=0,pairInterval=0;
        double guardAfter=0;
        auto countGuard=[&](double time){
            if(guardAfter>0&&!guardCounted&&time>=guardAfter){++m.avoided;guardCounted=true;}
        };
        auto fresh=[&]{return (pump.mailbox.load()&4)!=0;};
        auto interrupt=[&]{return fresh()||pump.failed.load()||stop.load();};
        auto collectDropped=[&]{
            if(!pred.pending)return true;
            if(!pred.ready())return false;
            double gpu=pred.take();
            m.dropped.add(gpu);
            pace.observeCancelled(gpu);
            return true;
        };
        // No millisecond-scale blocking wait: recheck the mailbox on every miss.
        auto admit=[&]{
            if(admitted)return true;
            DWORD rc=WaitForSingleObject(display.available,0);
            if(rc==WAIT_TIMEOUT){
                ++m.dxgiMiss;
                timer.idle(clockSec()+.00020,pump.wake.h);
                return false;
            }
            if(rc!=WAIT_OBJECT_0)throw std::runtime_error("DXGI wait failed");
            // Cancelled predictions retain their admission; never sleep twice.
            if(stop)return false;
            display.reflex.begin();
            admitted=true;
            return true;
        };
        auto collectAnalysis=[&]{
            if(!analysis.pending)return true;
            if(!analysis.ready())return false;
            double elapsed=analysis.take();
            if(measuredPair){
                m.analysis.add(elapsed);
                if(!flow.result[4])++m.rejected;
                else if(!flow.result[0]&&!flow.result[1])++m.stationary;
                // Widen next pair after a rejection or near the old search edge.
                // Alternate normal/wide on repeated failures to bound GPU load.
                int edge=std::max(std::abs(flow.result[0]),std::abs(flow.result[1]));
                flow.recover=!wasWide&&(!flow.result[4]||(edge>=28&&edge<=32));
            }
            return true;
        };
        auto prepareLatest=[&]{
            if(!analysisWanted||analysis.pending||interrupt())return;
            if(pace.saturated()){analysisWanted=false;return;}
            bool reference=pace.atTarget();
            if(reference)++m.reference;
            double gap=currentStamp-preparedStamp;
            bool continuous=!reference&&preparedStamp>0&&gap>.0005&&gap<=.100;
            measuredPair=continuous&&flow.valid>0;
            if(!continuous)flow.recover=false;
            // A skipped capture is not a scene reset. Use the actual luma-pair
            // interval instead of the latest capture-to-capture interval.
            pairInterval=measuredPair?gap:0;
            wasWide=measuredPair&&flow.recover;
            if(wasWide)++m.wide;
            analysis.start(flow.stream);
            flow.prepare(cap.color[current],continuous);
            analysis.finish(flow.stream);
            preparedStamp=currentStamp;
            analysisWanted=false;
        };
        auto amountAt=[&](double t){
            if(!pace.fraction(t)||pairInterval<=0||preparedStamp!=currentStamp)return 0.f;
            return float(std::clamp((t-currentStamp)/pairInterval,0.,1.5));
        };
        auto showReal=[&]{
            auto& src=display.raw[current];
            double accepted=clockSec();
            // No prediction, conversion or HUD work is queued on this stream.
            check(cuStreamWaitEvent(flow.direct,cap.ready[current],0));
            src.release(flow.direct);
            double submit{};
            display.present(src,false,&submit);
            admitted=false;
            if(pace.anchor>0){
                m.submitted.add(submit-pace.anchor);
                m.returned.add(clockSec()-pace.anchor);
                pace.advance(accepted,true);
            }
            ++m.real;
            guardCounted=false;guardAfter=0;
            // Mapping after the draw orders the next CUDA read. The capture
            // producer waits for reusable[current] before writing this slot.
            cap.color[current]=src.map(flow.stream);
            collectDropped();
            collectAnalysis();
            analysisWanted=!pace.saturated();
            prepareLatest();
            if(analysisWanted||pace.saturated())++m.unprepared;

        };
        SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
        m.epoch=clockSec();
        while(!stop&&!admit()){}
        if(!stop){
            showReal();
            pump.start();
            pace.deadline=clockSec()+pace.step;
            readyToShow=true;
        }
        while(!stop){
            if(pump.failed)throw std::runtime_error(pump.error);
            if(fresh()){
                if(!admit())continue;
                // Publish the old resource only after fencing its last GPU read.
                check(cuEventRecord(pump.reusable[current],flow.stream));
                current=pump.mailbox.exchange(current)&3;
                countGuard(pump.stamp[current]);
                currentStamp=pump.stamp[current];
                pace.accept(currentStamp);
                showReal();
                if(!fresh())m.publish(statsData,clockSec());
                continue;
            }
            double now=clockSec();
            if(!collectAnalysis()){
                timer.idle(now+.00010,pump.wake.h);
                continue;
            }
            prepareLatest();
            if(analysis.pending)continue;
            bool moving=flow.result[0]||flow.result[1];
            // Do not count unchanged copies as successfully generated motion.
            if(flow.valid<2||!amountAt(now)||!flow.result[4]||(!moving&&!(flow.local&&flow.valid>=3))){
                if(!fresh())WaitForSingleObject(pump.wake.h,2);
                continue;
            }
            // Never overwrite the events of an in-flight discarded launch.
            // Fresh captures above always bypass this work-stream wait.
            if(!collectDropped()){
                timer.idle(now+.00020,pump.wake.h);
                continue;
            }
            syncRate(now);
            auto plan=pace.plan(now);
            bool rasterPlan=false;
            if(beam.active&&!plan.held&&plan.issue<=now+pace.step){
                double rasterShow=0;
                if(beam.align(plan.show,rasterShow)){
                    if(pace.reserved(rasterShow))plan={pace.resume(),pace.resume(),true};
                    else {plan={rasterShow-pace.lead(),rasterShow,false};rasterPlan=true;}
                }
            }
            if(plan.held)guardAfter=pace.wakeTime(false)-pace.lead();
            countGuard(now);
            if(plan.issue>now){timer.idle(plan.issue,pump.wake.h);continue;}
            if(!admit()||interrupt())continue;
            now=clockSec();
            if(!rasterPlan)plan=pace.plan(now);
            if(plan.held||!amountAt(plan.show)) {
                // Wait interruptibly even when a prediction would expire before its target.
                if(!plan.held&&!fresh())WaitForSingleObject(pump.wake.h,1);
                continue;
            }
            auto& dst=display.synthetic[output];
            double mappedAt=clockSec();
            auto dest=dst.map(flow.stream);
            if(interrupt())continue;
            double start=clockSec();
            double at=std::max(plan.show,start);
            float amount=amountAt(at);
            if(!amount||pace.plan(start).held)continue;
            pred.start(flow.stream);
            flow.generate(cap.color[current],dest,amount);
            pred.finish(flow.stream);
            // Keep the buffer mapped until the decision to present. If a grab
            // arrives, the abandoned write stays ordered on the work stream.
            // The other stream is free to hand the fresh capture to D3D.
            double nextPoll=start+std::min(.0005,pace.lead()*.75);
            bool done=false;
            double completed=0;
            while(!interrupt()){
                double t=clockSec();
                if(!done && t>=nextPoll){
                    done=pred.ready();
                    if(done)completed=clockSec();
                    else nextPoll=t+((t-start)>.0008?.00020:.000025);
                }
                if(done&&t>=plan.show)break;
                timer.idle(done?plan.show:nextPoll,pump.wake.h);
            }
            if(interrupt()||!done){++m.cancelled;continue;}
            double due=clockSec();
            if(!amountAt(due)||pace.reserved(due)){
                ++m.cancelled;
                continue;
            }
            dst.release(flow.stream);
            double sent=clockSec();
            if(interrupt()||!amountAt(sent)||pace.reserved(sent)){++m.cancelled;continue;}
            display.present(dst,true);
            admitted=false;
            output^=1;
            ++m.gen;
            pace.advance(sent,false);
            double gpu=pred.take();
            m.warp.add(gpu);
            pace.observe(gpu,completed-mappedAt);
            if(beamEnabled)beam.observe(std::max(gpu,completed-mappedAt),clockSec()-sent);
            if(!fresh())m.publish(statsData,clockSec());
        }
        m.publish(statsData,clockSec(),true);
    }catch(const std::exception& ex){failure=ex.what();}
    PostMessageW(ui,finished,0,0);
}
HWND picker,fps,button,stats,overlay,game;
std::thread render;
bool closing=false;
std::wstring runSettings;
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
    RECT prior{};
    if(!IsWindowVisible(overlay)||!GetWindowRect(overlay,&prior)||prior.left!=p.x||prior.top!=p.y||
       prior.right-prior.left!=r.right||prior.bottom-prior.top!=r.bottom)
        SetWindowPos(overlay,HWND_TOPMOST,p.x,p.y,r.right,r.bottom,SWP_NOACTIVATE|SWP_SHOWWINDOW);
}
void toggle(HWND ui){
    if(render.joinable()){
        stop=true;
        ShowWindow(overlay,SW_HIDE);
        SetWindowTextW(button,L"Stopping...");
        return;
    }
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
    if(!pid||target<25||target>1000){
        MessageBoxW(ui,L"Select a window and enter 25 to 1000 FPS.",L"FG",MB_OK);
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
    runSettings=L"FG Global V14 | "+std::wstring(modes[mode])+L" | Target "+std::to_wstring(target)+
        L" | HUD "+(IsDlgButtonChecked(ui,18)==BST_CHECKED?L"on":L"off")+
        L" | Local "+((mode<=2&&IsDlgButtonChecked(ui,14)==BST_CHECKED)?L"on":L"off");
    if(mode==5)runSettings+=L" | HFOV "+std::to_wstring(fov);
    bool beamEnabled=IsDlgButtonChecked(ui,23)==BST_CHECKED;
    runSettings+=beamEnabled?L" | Beam experimental":L" | Beam off";
    statsData.clear();
    SetDlgItemTextW(ui,22,L"Copy timings");
    SetDlgItemTextW(ui,19,L"Collecting latency samples...");
    SetDlgItemTextW(ui,20,L"");
    SetDlgItemTextW(ui,21,L"");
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
    EnableWindow(GetDlgItem(ui,18),FALSE);
    EnableWindow(GetDlgItem(ui,23),FALSE);
    render=std::thread(run,ui,overlay,game,pid,target,IsDlgButtonChecked(ui,14)==BST_CHECKED,mode,fov,IsDlgButtonChecked(ui,18)==BST_CHECKED,beamEnabled);
}
std::wstring durationLabel(int us){
    return us<0?L"--":std::to_wstring(us)+L" us";
}
void updateStats(HWND w,bool final){
    const auto& d=statsData;
    std::wstring status=final?L"Stopped   |   ":L"";
    status+=std::to_wstring(d.real.load())+L" real   +   "+std::to_wstring(d.gen.load())+L" generated FPS";
    if(!final&&!d.samples.load())status=L"Measuring...";
    SetWindowTextW(stats,status.c_str());
    auto s=L"Grab to Present    p50 "+durationLabel(d.submit50.load())+L"    p95 "+durationLabel(d.submit95.load());
    SetDlgItemTextW(w,19,s.c_str());
    s=L"CUDA p95    Analysis "+durationLabel(d.analyze95.load())+L"    Prediction "+durationLabel(d.prediction95.load());
    SetDlgItemTextW(w,20,s.c_str());
    s=L"Through Present p95 "+durationLabel(d.returned95.load())+L"    Drops "+std::to_wstring(d.cancelled.load());
    SetDlgItemTextW(w,21,s.c_str());
}
void copyMetrics(HWND w){
    const auto& d=statsData;
    if(runSettings.empty())return;
    std::wstring data=runSettings+
        L"\r\nReal FPS "+std::to_wstring(d.real.load())+L" | Generated FPS "+std::to_wstring(d.gen.load())+
        L"\r\nGrab to Present p50 "+durationLabel(d.submit50.load())+L" | p95 "+durationLabel(d.submit95.load())+
        L" | N "+std::to_wstring(d.samples.load())+
        L"\r\nGrab to Present return p95 "+durationLabel(d.returned95.load())+
        L"\r\nCUDA analysis p95 "+durationLabel(d.analyze95.load())+L" | Prediction p95 "+durationLabel(d.prediction95.load())+
        L" | Dropped prediction p95 "+durationLabel(d.dropped95.load())+
        L"\r\nGaps guarded "+std::to_wstring(d.avoided.load())+L" | Predictions dropped "+std::to_wstring(d.cancelled.load())+
        L" | Analysis skipped "+std::to_wstring(d.unprepared.load())+
        L" | Reference only "+std::to_wstring(d.reference.load())+
        L"\r\nRejected motion pairs "+std::to_wstring(d.rejected.load())+
        L" | Stationary pairs "+std::to_wstring(d.stationary.load())+
        L" | Wide searches "+std::to_wstring(d.wide.load())+
        L" | DXGI admission polls missed "+std::to_wstring(d.dxgiMiss.load());
    size_t bytes=(data.size()+1)*sizeof(wchar_t);
    HGLOBAL mem=GlobalAlloc(GMEM_MOVEABLE,bytes);
    if(!mem)return;
    auto buffer=GlobalLock(mem);
    if(!buffer){GlobalFree(mem);return;}
    memcpy(buffer,data.c_str(),bytes);GlobalUnlock(mem);
    bool ok=false;
    if(OpenClipboard(w)){
        if(EmptyClipboard()&&SetClipboardData(CF_UNICODETEXT,mem))ok=true;
        CloseClipboard();
    }
    if(!ok)GlobalFree(mem);
    SetDlgItemTextW(w,22,ok?L"Copied":L"Retry copy");
}
LRESULT CALLBACK windowProc(HWND w,UINT m,WPARAM a,LPARAM b){
    switch(m){
    case WM_CREATE:{
        auto add=[&](const wchar_t* type,const wchar_t* label,DWORD style,int x,int y,int width,int height,int id){
            HWND child=CreateWindowW(type,label,WS_VISIBLE|WS_CHILD|style,x,y,width,height,w,(HMENU)(INT_PTR)id,GetModuleHandleW(nullptr),nullptr);
            SendMessageW(child,WM_SETFONT,(WPARAM)GetStockObject(DEFAULT_GUI_FONT),TRUE);
            return child;
        };
        add(L"STATIC",L"NvFBC PID   /   CUDA   /   Adaptive global search",0,16,15,360,20,0);
        picker=add(L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL,16,42,300,340,10);
        add(L"BUTTON",L"Refresh",0,325,40,76,25,12);
        add(L"STATIC",L"Dynamic target FPS",0,16,88,123,24,0);
        fps=add(L"EDIT",L"320",ES_NUMBER|WS_BORDER|ES_CENTER,146,84,70,24,11);
        button=add(L"BUTTON",L"Start",0,249,78,152,34,13);
        add(L"BUTTON",L"Local brightness prediction (experimental)",BS_AUTOCHECKBOX,16,188,390,22,14);
        stats=add(L"STATIC",L"Ready",0,16,131,390,24,0);
        add(L"STATIC",RegisterHotKey(w,1,MOD_NOREPEAT,VK_F8)?L"F8   Start / stop":L"F8 unavailable. Use Start / Stop.",0,16,159,370,22,0);
        add(L"BUTTON",L"Automatic HUD protection",BS_AUTOCHECKBOX,16,294,258,22,18);
        CheckDlgButton(w,18,BST_CHECKED);
        add(L"BUTTON",L"Copy timings",0,283,290,118,27,22);
        add(L"STATIC",L"Timing samples appear while running.",0,16,335,396,22,19);
        add(L"STATIC",L"",0,16,360,396,22,20);
        add(L"STATIC",L"",0,16,385,396,22,21);
        add(L"BUTTON",L"Raster beam racing (experimental, 2-4 bands)",BS_AUTOCHECKBOX,16,412,396,22,23);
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
        if(LOWORD(a)==22)copyMetrics(w);
        if(LOWORD(a)==12){refresh();updateMode(w);}
        if((LOWORD(a)==10||LOWORD(a)==15)&&HIWORD(a)==CBN_SELCHANGE)updateMode(w);
        if(LOWORD(a)==13) toggle(w);
        return 0;
    case WM_HOTKEY: toggle(w);return 0;
    case WM_TIMER:{
        if(stop){SetWindowTextW(stats,L"Stopping. Resume the game if capture is paused.");return 0;}
        if(!readyToShow){SetWindowTextW(stats,L"Starting capture and CUDA...");return 0;}
        follow();
        updateStats(w,false);
        return 0;}
    case finished:
        KillTimer(w,1);
        render.join();
        updateStats(w,true);
        DestroyWindow(overlay);
        EnableWindow(GetDlgItem(w,18),TRUE);
        EnableWindow(GetDlgItem(w,23),TRUE);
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
        if(render.joinable()){closing=true;stop=true;ShowWindow(overlay,SW_HIDE);}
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
    if(!wcscmp(args,L"--gpu-check"))return checkGpu();
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    WNDCLASSW wc{};
    wc.lpfnWndProc=windowProc;
    wc.hInstance=instance;
    wc.lpszClassName=L"FGDynamic";
    wc.hCursor=LoadCursor(nullptr,IDC_ARROW);
    wc.hbrBackground=(HBRUSH)(COLOR_BTNFACE+1);
    RegisterClassW(&wc);
    HWND ui=CreateWindowW(wc.lpszClassName,L"FG  |  Global V14 Beam",WS_OVERLAPPED|WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX,
        CW_USEDEFAULT,CW_USEDEFAULT,436,490,nullptr,nullptr,instance,nullptr);
    if(!ui) return 1;
    ShowWindow(ui,show);
    MSG msg;
    while(GetMessageW(&msg,nullptr,0,0)>0){TranslateMessage(&msg);DispatchMessageW(&msg);}
    return 0;
}
