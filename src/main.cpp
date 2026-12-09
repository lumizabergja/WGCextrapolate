#include "nvfbc_cuda_capture.h"
#include "flow.hpp"
#include "presenter.hpp"
#include "raw_mouse.hpp"
#include <chrono>
#include <cmath>
#include <iostream>
#include <filesystem>
#include <mmsystem.h>
#include <limits>
#include <iterator>
namespace {
using namespace fg;
using Clock=std::chrono::steady_clock;
int64_t ns(){return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now().time_since_epoch()).count();}
struct CaptureGuard{NvFbcCudaCaptureBackend backend;~CaptureGuard(){backend.Shutdown();}};
struct Timer{Timer(){timeBeginPeriod(1);}~Timer(){timeEndPeriod(1);}};
HWND targetWindow(DWORD pid){struct Search{DWORD pid;HWND window=nullptr;uint64_t area=0;}s{pid};EnumWindows([](HWND w,LPARAM l)->BOOL{auto& s=*reinterpret_cast<Search*>(l);DWORD p=0;GetWindowThreadProcessId(w,&p);RECT r{};if(p==s.pid&&IsWindowVisible(w)&&!GetWindow(w,GW_OWNER)&&GetClientRect(w,&r)){uint64_t a=uint64_t(std::max(0L,r.right))*std::max(0L,r.bottom);if(a>s.area){s.area=a;s.window=w;}}return TRUE;},reinterpret_cast<LPARAM>(&s));return s.window;}
void captureCheck(bool b,const std::wstring& e){if(!b){std::wcerr<<L"Capture: "<<e<<L"\n";throw std::runtime_error("NvFBC PID capture stopped; no fallback");}}
}
int wmain(int argc,wchar_t** argv){try{
    if(argc<2){std::wcout<<L"Usage: FG.exe PID [yaw_degrees_per_count] [pitch_degrees_per_count] [horizontal_fov_degrees] [capture_input_age_ms]\n";return 2;}
    DWORD pid=std::stoul(argv[1]);double yaw=argc>2?std::stod(argv[2]):.033,pitch=argc>3?std::stod(argv[3]):.033,fov=argc>4?std::stod(argv[4]):90,lag=argc>5?std::stod(argv[5]):0;
    if(!std::isfinite(yaw)||!std::isfinite(pitch)||!std::isfinite(fov)||!std::isfinite(lag)||fov<30||fov>160||lag<0||lag>100||std::abs(yaw)>1||std::abs(pitch)>1)throw std::runtime_error("Invalid calibration parameters");
    HWND target=targetWindow(pid);if(!target)throw std::runtime_error("Target process has no visible game window");
    LARGE_INTEGER qfreq{};QueryPerformanceFrequency(&qfreq);const auto lagTicks=int64_t(lag*.001*qfreq.QuadPart);const double rad=3.141592653589793/180;
    std::cout<<"Switch to the selected game window. Press END to cancel.\n";
    const auto foregroundDeadline=ns()+30000000000LL;
    for(;;){DWORD foregroundPid=0;GetWindowThreadProcessId(GetForegroundWindow(),&foregroundPid);if(foregroundPid==pid)break;if(!IsWindow(target)||(GetAsyncKeyState(VK_END)&0x8000)||ns()>foregroundDeadline)throw std::runtime_error("Target game did not become foreground");Sleep(25);}
    Timer timer;Mouse mouse(pid);Presenter presenter;CaptureGuard guard;auto& cap=guard.backend;std::wstring e;LARGE_INTEGER first{};
    captureCheck(cap.Init(pid,e),e);captureCheck(cap.Preflight(first,e),e);
    const UINT w=cap.SourceWidth(),h=cap.SourceHeight(),rawPitch=cap.BufferWidth()*4,gw=(w+1)/2,gh=(h+1)/2;
    if(!w||!h||rawPitch<uint64_t(w)*4||uint64_t(rawPitch)*h>cap.MaxBufferSize()||uint64_t(gw)*gh*4>cap.MaxBufferSize())throw std::runtime_error("Invalid capture or flow footprint");
    Cuda cuda;captureCheck(cap.EnterProducerThread(e),e);auto adapter=cuda.luid();cap.LeaveProducerThread();
    wchar_t path[32768]{};auto count=GetModuleFileNameW(nullptr,path,DWORD(std::size(path)));if(!count||count>=std::size(path))throw std::runtime_error("Cannot resolve executable directory");
    presenter.init(adapter,w,h,cap.MaxBufferSize(),std::filesystem::path(path).parent_path()/L"predict.hlsl");
    HANDLE handles[3]={presenter.share[0].h,presenter.share[1].h,presenter.share[2].h};captureCheck(cap.BindD3D12Buffers(handles,presenter.allocSize,presenter.bytes,presenter.readyHandle.h,e),e);captureCheck(cap.EnterProducerThread(e),e);
    Flow flow(cuda,reinterpret_cast<CUcontext>(cap.CudaContext()),w,h);
    std::cout<<"FG InputDriven V1 | NvFBC CUDA PID "<<pid<<" | "<<w<<"x"<<h<<" | NVOFA 2x2 FAST | 60->320 target | END to stop\n";
    if(!cap.LastSourcePid())std::cout<<"Warning: preflight did not report source PID; PID requested but metadata does not verify identity.\n";
    const auto start=ns();uint64_t ct=0,ot=0,seq=0,frames=0,presents=0;int64_t retry=0,lastReport=start;unsigned latest=0;bool anchored=false,hasFlow=false,active=false;int64_t anchor=0,previous=0;
    V2 anchorMouse{},pastMouse{};double pairSeconds=1.0/60.0;const double focal=w*.5/std::tan(fov*rad*.5);
    while(presenter.messages()&&IsWindow(target)&&!(GetAsyncKeyState(VK_END)&0x8000)){
        DWORD fgpid=0;GetWindowThreadProcessId(GetForegroundWindow(),&fgpid);bool visible=fgpid==pid&&!IsIconic(target);
        if(!visible){if(active){presenter.show(target,false);active=false;anchored=false;hasFlow=false;}Sleep(10);continue;}
        if(!active){ct=fg::nextTick(start,ns(),60);ot=fg::nextTick(start,ns(),320);retry=0;active=true;}
        auto now=ns();
        if(now>=fg::deadline(start,ot,320)){
            ot=fg::nextTick(start,now,320);
            if(anchored){presenter.show(target,true);const int64_t inputTime=fg::qpc();const auto live=mouse.at(inputTime)-anchorMouse;const double age=std::max(0.0,double(inputTime-anchor)/qfreq.QuadPart);
                Params p{};p.w=w;p.h=h;p.rawPitch=rawPitch;p.flowPitch=gw*4;p.gw=gw;p.gh=gh;p.hasFlow=hasFlow?1:0;p.alpha=float(std::clamp(age/pairSeconds,0.0,2.0));p.focal=float(focal);
                auto angle=[](double count,double gain){return float(std::clamp(count*gain,-.20,.20));};
                p.pastYaw=angle(pastMouse.x,yaw*rad);p.pastPitch=angle(pastMouse.y,pitch*rad);p.liveYaw=angle(live.x,yaw*rad);p.livePitch=angle(live.y,pitch*rad);p.residualLimit=64;
                if(presenter.draw(latest,seq,p))presents++;
            }
        }
        now=ns();
        if(now>=fg::deadline(start,ct,60)&&now>=retry){
            const unsigned next=anchored?(latest^1):0;LARGE_INTEGER stamp{};e.clear();auto result=cap.GrabToSlot(next,seq+1,stamp,e,true);
            if(result==NvFbcGrabResult::Timeout){retry=ns()+500000;}
            else if(result==NvFbcGrabResult::Frame){
                cuda.synchronize();if(cap.LastSourcePid()&&cap.LastSourcePid()!=pid)throw std::runtime_error("Capture PID mismatch");if(cap.SourceWidth()!=w||cap.SourceHeight()!=h||cap.BufferWidth()*4!=rawPitch)throw std::runtime_error("Capture dimensions changed; restart FG");
                const auto nextAnchorMouse=mouse.at(stamp.QuadPart-lagTicks);flow.ingest(next,cap.SlotPointer(next),rawPitch);
                if(anchored){flow.estimate(next,latest,cap.SlotPointer(2));previous=anchor;pastMouse=nextAnchorMouse-anchorMouse;pairSeconds=std::clamp(double(stamp.QuadPart-previous)/qfreq.QuadPart,.001,.1);hasFlow=true;}else{pastMouse={};hasFlow=false;}
                latest=next;anchor=stamp.QuadPart;anchorMouse=nextAnchorMouse;anchored=true;seq++;frames++;ct=fg::nextTick(start,ns(),60);retry=0;
            }else{if(result==NvFbcGrabResult::Protected)throw std::runtime_error("NvFBC reported protected content; stopping");captureCheck(false,e);}
        }
        if(ns()-lastReport>=1000000000){std::cout<<"Capture "<<frames<<" | Presented "<<presents<<" (submitted, not measured scanout)\n";frames=presents=0;lastReport=ns();}
        if(ns()+500000<std::min(fg::deadline(start,ot,320),std::max(fg::deadline(start,ct,60),retry)))Sleep(1);else SwitchToThread();
    }
    presenter.show(target,false);cuda.synchronize();return 0;
}catch(const std::exception& e){std::cerr<<"Stopped: "<<e.what()<<"\n";return 1;}}
