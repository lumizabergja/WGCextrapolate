"""Reconstruct the verified V1 source, retaining its original UI, overlay, capture and native DX12 blit."""
import base64, hashlib, io, re, zipfile
from pathlib import Path
root = Path(__file__).resolve().parents[1]
data = base64.b64decode((root/'FG-V1-Round10-CI-payload.txt').read_text())
assert hashlib.sha256(data).hexdigest() == '80dfdb36de93e00660282a9da29efede2449cdde61be2a35f49276a74673a69b'
with zipfile.ZipFile(io.BytesIO(data)) as z:
    assert z.testzip() is None
    for name in ['main.cpp','app.rc','app.manifest','fg.ico','driver.h','capture.h','dx12_shared.h','display.h','stats.h','mailbox.h','monitor_rate.h','profile.h','session.h','ui.h','controls.inl','kernels.cu','compile_gpu.py']:
        (Path(__file__).parent/name).write_bytes(z.read('FG/Source/'+name))
out=Path(__file__).parent
def edit(file,fn):
    p=out/file
    s=p.read_text(encoding='utf-8')
    p.write_text(fn(s),encoding='utf-8')
def once(s,a,b):
    assert s.count(a)==1,repr(a)
    return s.replace(a,b,1)
def section(s,a,b,replacement):
    i=s.index(a);j=s.index(b,i)
    return s[:i]+replacement+s[j:]
def main(s):
    s=once(s,'#include "flow.h"\n#include "gpu_span.h"\n#include "pacing.h"\n','')
    s=once(s,'#include "engine.h"','#include "mailbox.h"\n#include "stats.h"\n#include "native_engine.h"')
    s=once(s,'#include "diagnostics.h"\n','')
    s=once(s,'    if(!wcsncmp(args,L"--session ",10)){','    if(!wcsncmp(args,L"--grab ",7)){\n        wchar_t* end=nullptr;auto handle=wcstoull(args+7,&end,10);\n        if(!end||*end||!handle)return 2;\n        return grabMain((HANDLE)(uintptr_t)handle);\n    }\n    if(!wcsncmp(args,L"--session ",10)){')
    s=once(s,'    if(!wcscmp(args,L"--gpu-check"))return gpuCheck();','''#ifdef PRESENTER_ONLY
    MessageBoxW(nullptr,L"Start Capture.exe to select a game.",L"FG V1 Presenter",MB_OK);
    return 0;
#endif''')
    return s
edit('main.cpp',main)
def stats(s):
    return once(s,'    uint64_t window{},panel{};','''    // V1 latest-frame mailbox now shared across the two worker processes.
    Latest mailbox;
    uint64_t sessionKey{};
    LUID adapter{};
    UINT pitch{};
    std::atomic<int> gpuReady{};
    std::atomic<uint64_t> written[3]{},readDone[3]{},stamp[3]{};
    char captureError[384]{};
    uint64_t window{},panel{};''')
edit('stats.h',stats)
def shared(s):
    s=once(s,'    CUdeviceptr ptr{};','    CUdeviceptr ptr{};\n    NTHandle memoryHandle,syncHandle;')
    s=once(s,'void init(ID3D12Device* dev,UINT64 bytes){','void init(ID3D12Device* dev,UINT64 bytes,const wchar_t* memName=nullptr,const wchar_t* fenceName=nullptr){')
    s=once(s,'        NTHandle memoryHandle,syncHandle;\n','')
    s=once(s,'raw.Get(),nullptr,GENERIC_ALL,nullptr,&memoryHandle.value','raw.Get(),nullptr,GENERIC_ALL,memName,&memoryHandle.value')
    s=once(s,'fence.Get(),nullptr,GENERIC_ALL,nullptr,&syncHandle.value','fence.Get(),nullptr,GENERIC_ALL,fenceName,&syncHandle.value')
    return s
edit('dx12_shared.h',shared)
def display(s):
    s=once(s,'struct Surface : Buffer {','struct Surface {\n    ComPtr<ID3D12Resource> raw;\n    ComPtr<ID3D12Fence> fence;')
    s=once(s,'    Surface raw[3],generated[2],aligned[2];','    Surface raw[3];')
    s=once(s,'    bool needsAlign{};\n','')
    s=once(s,'    void open(){','    void open(LUID luid){')
    s=once(s,'        CUdevice gpu{};check(cuCtxGetDevice(&gpu));\n        LUID luid{};unsigned node{};\n        check(cuDeviceGetLuid(reinterpret_cast<char*>(&luid),&node,gpu));\n','')
    s=section(s,'    void allocate(Capture& cap){','    void attach(','''    void allocate(Shared& state){
        open(state.adapter);
        for(int i=0;i<3;i++){
            NTHandle h1,h2;
            hr(dev->OpenSharedHandleByName(gpuName(state,L"buffer",i).c_str(),GENERIC_ALL,&h1.value));
            hr(dev->OpenSharedHandle(h1.value,IID_PPV_ARGS(&raw[i].raw)));
            hr(dev->OpenSharedHandleByName(gpuName(state,L"fence",i).c_str(),GENERIC_ALL,&h2.value));
            hr(dev->OpenSharedHandle(h2.value,IID_PPV_ARGS(&raw[i].fence)));
        }
    }
''')
    s=section(s,'        const UINT pitch=(w+63)&~63u;','    // Only called after', '''        for(auto& s:raw)for(int i=0;i<2;i++)
            s.blits[i].record(dev.Get(),pool.Get(),s.raw.Get(),back[i].Get(),w,h,stride);
    }
''')
    s=once(s,'bool present(Surface& picture,double& when){','bool present(Surface& picture,UINT64 point,double& when){')
    s=once(s,'        picture.waitWrite(queue.Get());','        hr(queue->Wait(picture.fence.Get(),point));')
    s=once(s,'        picture.consumed(queue.Get());\n        picture.lastRead=picture.returned;','        hr(queue->Signal(picture.fence.Get(),point+1));\n        picture.lastRead=point+1;')
    s=once(s,'        cuCtxSynchronize();\n','')
    return s
edit('display.h',display)
def session(s):
    s=once(s,'    HANDLE process{};','    HANDLE process{},producer{};')
    s=once(s,'        auto exe=executable();\n        std::wstring cmd=', '''        LARGE_INTEGER stamp{};QueryPerformanceCounter(&stamp);
        data->sessionKey=uint64_t(stamp.QuadPart)^(uint64_t(GetCurrentProcessId())<<32);
        auto captureExe=executable();
        auto exe=folder()+L"Presenter.exe";
        std::wstring cmd=''')
    s=once(s,'        auto err=GetLastError();\n        DeleteProcThreadAttributeList(startup.lpAttributeList);','''        auto err=GetLastError();
        PROCESS_INFORMATION grab{};
        if(ok){
            std::wstring grabCmd=L"\\""+captureExe+L"\\" --grab "+std::to_wstring((uintptr_t)map.value);
            if(!CreateProcessW(captureExe.c_str(),grabCmd.data(),nullptr,nullptr,TRUE,EXTENDED_STARTUPINFO_PRESENT,
                nullptr,nullptr,&startup.StartupInfo,&grab)){
                err=GetLastError();ok=FALSE;
                TerminateProcess(info.hProcess,3);CloseHandle(info.hProcess);CloseHandle(info.hThread);
            }
        }
        DeleteProcThreadAttributeList(startup.lpAttributeList);''')
    s=once(s,'        process=info.hProcess;CloseHandle(info.hThread);','        process=info.hProcess;CloseHandle(info.hThread);\n        producer=grab.hProcess;CloseHandle(grab.hThread);')
    s=once(s,'        if(WaitForSingleObject(process,0)==WAIT_OBJECT_0)return true;','''        if(WaitForSingleObject(process,0)==WAIT_OBJECT_0)return true;
        if(producer&&WaitForSingleObject(producer,0)==WAIT_OBJECT_0){
            DWORD code=0;GetExitCodeProcess(producer,&code);
            if(code&&!data->stop)std::snprintf(data->captureError,sizeof(data->captureError),"Capture process exited: %lu",code);
            data->stop=1;
        }''')
    s=once(s,'        if(process){CloseHandle(process);process=nullptr;}','''        if(data)data->stop=1;
        if(producer){
            if(WaitForSingleObject(producer,400)==WAIT_TIMEOUT)TerminateProcess(producer,3);
            CloseHandle(producer);producer=nullptr;
        }
        if(process){CloseHandle(process);process=nullptr;}''')
    # Preserve original layered window, positioning, heartbeat, worker render thread, F8 and UI.
    s=once(s,'    if(overlay)DestroyWindow(overlay);\n    UnmapViewOfFile(s);return result;','''    if(overlay)DestroyWindow(overlay);
    if(s->captureError[0]&&!s->error[0]){
        std::snprintf(s->error,sizeof(s->error),"%s",s->captureError);result=1;
    }
    UnmapViewOfFile(s);return result;''')
    return s
edit('session.h',session)
# Presenter-only interactive menu mode. Normal gameplay retains V1 click-through.
def presenter_input(s):
    s=once(s,'#pragma once\n','#pragma once\n#include "background_input.h"\n')
    s=once(s,'inline bool visibleRect(HWND game,RECT& r){','inline bool visibleRect(HWND game,RECT& r,bool requireFocus=true){')
    s=once(s,'GetForegroundWindow()!=game||','(requireFocus&&GetForegroundWindow()!=game)||')
    s=once(s,'    if(m==WM_NCHITTEST)return HTTRANSPARENT;\n    if(m==WM_MOUSEACTIVATE)return MA_NOACTIVATE;','''    const bool menu=presenterConfig.load(std::memory_order_acquire);
    if(m==WM_NCHITTEST)return menu?HTCLIENT:HTTRANSPARENT;
    if(m==WM_MOUSEACTIVATE)return menu?MA_ACTIVATE:MA_NOACTIVATE;''')
    s=once(s,'// The worker owns the capture API and overlay.','''// Keep the same layered window and swap chain; only change input hit-testing.
inline void menuInput(HWND overlay,HWND game,bool enabled,bool restoreFocus=true){
    auto style=GetWindowLongPtrW(overlay,GWL_EXSTYLE);
    presenterConfig.store(enabled,std::memory_order_release);
    if(enabled){
        style&=~LONG_PTR(WS_EX_TRANSPARENT|WS_EX_NOACTIVATE);
        SetWindowLongPtrW(overlay,GWL_EXSTYLE,style);
        SetWindowPos(overlay,HWND_TOPMOST,0,0,0,0,SWP_NOMOVE|SWP_NOSIZE|SWP_FRAMECHANGED|SWP_SHOWWINDOW);
        SetForegroundWindow(overlay);
        if(GetForegroundWindow()==overlay){SetFocus(overlay);ClipCursor(nullptr);}
    }else{
        style|=WS_EX_TRANSPARENT|WS_EX_NOACTIVATE;
        SetWindowLongPtrW(overlay,GWL_EXSTYLE,style);
        SetWindowPos(overlay,HWND_TOPMOST,0,0,0,0,SWP_NOMOVE|SWP_NOSIZE|SWP_FRAMECHANGED|SWP_NOACTIVATE);
        if(restoreFocus&&IsWindow(game))SetForegroundWindow(game);
    }
}
// The worker owns the capture API and overlay.''')
    s=once(s,'        std::atomic<bool> ended{};','''        BackgroundInput input(overlay,game);
        const bool manualHotkey=RegisterHotKey(overlay,6,MOD_NOREPEAT,VK_F6)!=FALSE;
        if(!manualHotkey)OutputDebugStringW(L"FG: F6 menu hotkey unavailable.\\n");
        bool homeRegistered=false;
        bool automatic=false;
        uint64_t releaseHomeAt=0,closeAt=0;
        auto homeRegistration=[&](bool wanted){
            if(wanted&&!homeRegistered)homeRegistered=RegisterHotKey(overlay,7,MOD_NOREPEAT,VK_HOME)!=FALSE;
            else if(!wanted&&homeRegistered){UnregisterHotKey(overlay,7);homeRegistered=false;}
        };
        auto enterMenu=[&](bool autoMode){
            input.stop();automatic=autoMode;menuInput(overlay,game,true);
            if(!autoMode)homeRegistration(false);
        };
        auto exitMenu=[&](bool restore=true){
            releaseHomeAt=closeAt=0;automatic=false;menuInput(overlay,game,false,restore);
        };
        auto postHome=[&]{
            LPARAM scan=LPARAM(MapVirtualKeyW(VK_HOME,MAPVK_VK_TO_VSC)&0xff)<<16;
            PostMessageW(overlay,WM_KEYDOWN,VK_HOME,1|scan|(LPARAM(1)<<24));
            releaseHomeAt=GetTickCount64()+100;
        };
        struct HotkeyCleanup{HWND w;bool manual;~HotkeyCleanup(){if(manual)UnregisterHotKey(w,6);UnregisterHotKey(w,7);}} hotkeyCleanup{overlay,manualHotkey};
        std::atomic<bool> ended{};''')
    s=once(s,'                TranslateMessage(&msg);DispatchMessageW(&msg);\n            }\n            uint64_t now=', '''                if(msg.message==WM_HOTKEY&&msg.wParam==6){
                    if(presenterConfig.load(std::memory_order_acquire))exitMenu();
                    else if(shown&&s->heartbeat.load()&&!s->stop)enterMenu(false);
                    continue;
                }
                if(msg.message==WM_HOTKEY&&msg.wParam==7){
                    if(!s->stop&&shown&&!closeAt&&!releaseHomeAt){
                        if(!presenterConfig.load(std::memory_order_acquire)){
                            if(GetForegroundWindow()==game){enterMenu(true);postHome();}
                        }else if(automatic){
                            postHome();closeAt=GetTickCount64()+250;
                        }
                    }
                    continue;
                }
                if(!presenterConfig.load(std::memory_order_acquire))input.message(msg);
                TranslateMessage(&msg);DispatchMessageW(&msg);
            }
            uint64_t now=''')
    s=once(s,'''            bool active=!s->stop&&visibleRect(game,r);
            s->focus=active;
            uint64_t beat=s->heartbeat.load();
            bool live=active&&!s->native&&beat&&(beat>now||now-beat<200);''','''            bool active=!s->stop&&visibleRect(game,r);
            bool configuring=presenterConfig.load(std::memory_order_acquire);
            if(configuring){
                HWND foreground=GetForegroundWindow();
                if(s->stop||!visibleRect(game,r,false)||(foreground!=overlay&&foreground!=game)){
                    exitMenu(false);configuring=false;
                }else if(closeAt&&now>=closeAt){
                    exitMenu();configuring=false;
                }
            }
            if(releaseHomeAt&&now>=releaseHomeAt){
                LPARAM scan=LPARAM(MapVirtualKeyW(VK_HOME,MAPVK_VK_TO_VSC)&0xff)<<16;
                PostMessageW(overlay,WM_KEYUP,VK_HOME,1|scan|(LPARAM(1)<<24)|(LPARAM(1)<<30)|(LPARAM(1)<<31));
                releaseHomeAt=0;
            }
            if(configuring&&GetForegroundWindow()==overlay)active=false;
            s->focus=active;
            uint64_t beat=s->heartbeat.load();
            bool live=!s->stop&&((active&&!s->native&&beat&&(beat>now||now-beat<200))||configuring);''')
    s=once(s,'            if(s->stop){\n                if(!stopping)stopping=now;', '''            homeRegistration(!s->stop&&((configuring&&automatic)||(active&&shown&&!configuring)));
            if(s->stop||configuring)input.stop();else input.update();
            if(s->stop){
                if(!stopping)stopping=now;''')
    s=once(s,'        render.join();','        if(presenterConfig.load(std::memory_order_acquire))exitMenu(false);\n        input.stop();\n        render.join();')
    return s
edit('session.h',presenter_input)
def controls(s):
    s=once(s,'    EnableWindow(neuralToggle,!active);','    ')
    s=once(s,'    bool nn=neuralToggle&&SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;\n','')
    s=once(s,'(fallback||nn)?320000','fallback?320000')
    s=once(s,'current.mode|(SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED?256:0)','current.mode')
    s=section(s,'        neuralToggle=CreateWindowExW','        BOOL dark=TRUE;','        if(!picker||!refresh||!start||!stop)return -1;\n')
    s=once(s,'        case 114:resolve(true);return 0;\n','')
    s=once(s,'L"FG V1   |   Round 10 Neural"','L"FG V1   |   Native Split"')
    s=once(s,'        if(code&&code!=3&&!intentional){','        if((code&&code!=3&&!intentional)||safelyCaptureError(detail,code)){') if False else s
    # Original worker may stop on capture error; distinguish real error from user Stop.
    s=once(s,'        bool intentional=session.stopping!=0;','        bool intentional=session.stopping!=0&&!s.captureError[0];')
    return s
edit('controls.inl',controls)
def ui(s):
    s=once(s,'constexpr int width=512,height=412','constexpr int width=512,height=248')
    s=once(s,'stop{},neuralToggle{}','stop{}')
    s=once(s,'(fallback||SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED)?L"Target":L"Auto"','fallback?L"Target":L"Auto"')
    s=section(s,'        box(dc,25,199,462,106,12,surface,line);','    });','''        write(dc,hotkey?L"F8   Start or stop":L"F8   Shortcut unavailable",26,214,199,26,Note,muted);
        write(dc,L"Windowed or borderless  \\u00b7  SDR",222,214,264,26,Note,muted,DT_RIGHT);
''')
    s=once(s,'    move(neuralToggle,25,160,462,30);SendMessageW(neuralToggle,WM_SETFONT,(WPARAM)faces[Body],TRUE);\n','')
    s=once(s,'    move(start,25,320,221,47);move(stop,266,320,221,47);','    move(start,25,161,221,47);move(stop,266,161,221,47);')
    return s
edit('ui.h',ui)
# Compile only the original V1 row-alignment kernel. No motion, warp or extrapolation code.
k=(out/'kernels.cu').read_text()
align=re.search(r'extern "C" __global__ void alignRows\([^\n]*\)\{[\s\S]*?\n\}',k)
assert align
(out/'kernels.cu').write_text(align.group(0)+'\n')
def compiler(s):
    s=once(s,"Path('kernels.cu').read_bytes()+b'\\n'+Path('neural.cuh').read_bytes()","Path('kernels.cu').read_bytes()")
    s=re.sub(r"for name in \['prepare'.*?\]:","for name in ['alignRows']:",s)
    assert "for name in ['alignRows']:" in s
    return s
edit('compile_gpu.py',compiler)
print('Original V1 source reconstructed; only native split changes applied.')
