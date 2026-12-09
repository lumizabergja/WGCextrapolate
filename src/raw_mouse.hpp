#pragma once
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <deque>
#include <mutex>
#include <thread>
#include <future>
#include <stdexcept>
#include "prediction.hpp"
namespace fg {
inline int64_t qpc(){LARGE_INTEGER x;QueryPerformanceCounter(&x);return x.QuadPart;}
class Mouse {
    struct Sample {int64_t t;V2 total;};
    DWORD pid;std::mutex m;std::deque<Sample> history;V2 total{};
    std::thread th;DWORD threadId=0;
    static LRESULT CALLBACK proc(HWND w,UINT msg,WPARAM wp,LPARAM lp){
        if(msg==WM_NCCREATE)SetWindowLongPtrW(w,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(reinterpret_cast<CREATESTRUCTW*>(lp)->lpCreateParams));
        auto self=reinterpret_cast<Mouse*>(GetWindowLongPtrW(w,GWLP_USERDATA));
        if(msg==WM_INPUT && self){RAWINPUT ri{};UINT sz=sizeof(ri);DWORD fgpid=0;GetWindowThreadProcessId(GetForegroundWindow(),&fgpid);
            if(fgpid==self->pid && GetRawInputData(reinterpret_cast<HRAWINPUT>(lp),RID_INPUT,&ri,&sz,sizeof(RAWINPUTHEADER))!=UINT(-1) && ri.header.dwType==RIM_TYPEMOUSE && !(ri.data.mouse.usFlags&MOUSE_MOVE_ABSOLUTE)){
                std::lock_guard<std::mutex> lock(self->m);self->total=self->total+V2{double(ri.data.mouse.lLastX),double(ri.data.mouse.lLastY)};self->history.push_back({qpc(),self->total});if(self->history.size()>8192)self->history.pop_front();
            }
        }
        return DefWindowProcW(w,msg,wp,lp);
    }
public:
    explicit Mouse(DWORD target):pid(target){history.push_back({qpc(),{}});std::promise<bool> ready;auto fut=ready.get_future();th=std::thread([this,&ready]{
        threadId=GetCurrentThreadId();WNDCLASSW cls{};cls.lpfnWndProc=proc;cls.hInstance=GetModuleHandleW(nullptr);cls.lpszClassName=L"FGFreshRawMouse";RegisterClassW(&cls);
        HWND w=CreateWindowExW(0,cls.lpszClassName,L"",0,0,0,0,0,HWND_MESSAGE,nullptr,cls.hInstance,this);
        RAWINPUTDEVICE dev{1,2,RIDEV_INPUTSINK,w};bool ok=w&&RegisterRawInputDevices(&dev,1,sizeof(dev));ready.set_value(ok);
        if(ok){MSG msg;while(GetMessageW(&msg,nullptr,0,0)>0){TranslateMessage(&msg);DispatchMessageW(&msg);}}
        if(w)DestroyWindow(w);
    });if(!fut.get()){th.join();throw std::runtime_error("Raw Input initialization failed");}}
    ~Mouse(){if(th.joinable()){PostThreadMessageW(threadId,WM_QUIT,0,0);th.join();}}
    V2 at(int64_t t){std::lock_guard<std::mutex> lock(m);for(auto i=history.rbegin();i!=history.rend();++i)if(i->t<=t)return i->total;return history.empty()?V2{}:history.front().total;}
};
}
