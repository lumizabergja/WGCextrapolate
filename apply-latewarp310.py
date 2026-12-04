from pathlib import Path
import hashlib, zipfile, re
archive=Path("FG-RTX5060Ti-V133-Source.zip")
assert hashlib.sha256(archive.read_bytes()).hexdigest()=="fea09eda8bac77d2c1f316b2f727bf633ae00c77e8ea5f5f86d2ba4a9ad98fd5"
with zipfile.ZipFile(archive) as z: z.extractall("latewarp310")
root=Path("latewarp310")
p=root/"source/main.cpp"
assert hashlib.sha256(p.read_bytes()).hexdigest()=="50aa389cd8ac79a8a4154086451110c877dd050d3b3062762f32a51f6ac89990"
s=p.read_text(encoding="utf-8")
def rep(a,b):
    global s
    assert s.count(a)==1, (a[:100],s.count(a))
    s=s.replace(a,b,1)
rep("static constexpr bool frameWarpEnabled_=false; // Legacy NGX/Streamline path stays disabled.","static constexpr bool frameWarpEnabled_=false; // No swapchain hook / post-FG path.\n    static constexpr bool standaloneLatewarp_=true; // Native NGX on each captured source image.")
rep("return !frameWarpEnabled_ || (gFastPostWarp && multiplier_!=1 &&\n            gDirectCudaColorCopy && gDirectPostWarpColor);","return !standaloneLatewarp_ && (!frameWarpEnabled_ || (gFastPostWarp && multiplier_!=1 &&\n            gDirectCudaColorCopy && gDirectPostWarpColor));")
rep("!targetValue || multiplierIndex>6 || dynamicTarget>1000 || (dynamicTarget>0 && dynamicTarget<30) ||\n           (multiplierIndex!=6 && dynamicTarget!=0) || warp!=0 || grid!=4)","!targetValue || multiplierIndex!=0 || dynamicTarget!=0 || warp!=0 || grid!=4)")
rep('label(L"Game",18,17,80,22);','label(L"Window",18,17,80,22);')
rep('label(L"Multiplier",18,90,150,22);','label(L"Mode",18,90,150,22);')
rep('18,115,153,220,control_,reinterpret_cast<HMENU>(IDC_MULTIPLIER),instance_,nullptr);\n    for(const wchar_t* item : {L"Off",L"2x",L"3x",L"4x",L"5x",L"6x",L"Dynamic"})','18,115,200,220,control_,reinterpret_cast<HMENU>(IDC_MULTIPLIER),instance_,nullptr);\n    for(const wchar_t* item : {L"NGX Latewarp"})')
rep('label(L"Dynamic target (0 = monitor Hz)",197,90,363,22);\n    HWND dynamicTarget=CreateWindowW(L"EDIT",L"0",WS_CHILD|WS_VISIBLE|WS_BORDER|ES_NUMBER|ES_AUTOHSCROLL,','label(L"Optical flow",240,90,320,22);\n    HWND dynamicTarget=CreateWindowW(L"EDIT",L"0",WS_CHILD|WS_BORDER|ES_NUMBER|ES_AUTOHSCROLL,')
rep('EnableWindow(dynamicTarget,FALSE);\n    CreateWindowW(L"BUTTON",L"Start"','EnableWindow(dynamicTarget,FALSE);\n    label(L"NvOFA CUDA 4x4 FAST | FG OFF",240,121,320,24);\n    CreateWindowW(L"BUTTON",L"Start"')
start=s.index("    LRESULT selectedMultiplier = SendDlgItemMessageW(control_, IDC_MULTIPLIER")
end=s.index("    nvofGrid_=4; // Turing: 4x4 FAST only.",start)
s=s[:start]+"    const LRESULT selectedMultiplier=0;\n    multiplier_=1; // Strictly one presentation per accepted source frame.\n    dynamicTargetFps_=0;\n"+s[end:]
rep("if(v130WarpEnabled_ || (frameWarpEnabled_ && gDedicatedMouseThread) || v118Mouse)","if(v130WarpEnabled_ || ((frameWarpEnabled_ || standaloneLatewarp_) && gDedicatedMouseThread) || v118Mouse)")
rep("} else if(frameWarpEnabled_) {\n        RAWINPUTDEVICE","} else if(frameWarpEnabled_ || standaloneLatewarp_) {\n        RAWINPUTDEVICE")
rep("if(frameWarpEnabled_) {\n        ComPtr<ID3DBlob> protectedPs;","if(frameWarpEnabled_ || standaloneLatewarp_) {\n        ComPtr<ID3DBlob> protectedPs;")
rep("NVIDIA NGX Latewarp ready: warp captured REAL frame before DLSS-G; generated frames bypass NGX warp.","NVIDIA NGX Latewarp initialized; warp-only, no frame generation. External approximate camera and flat depth.")
rep("uint64_t frameSequence, float syntheticOffsetPixels) {\n    sourceSlot %= kCaptureSlots;","uint64_t frameSequence, float syntheticOffsetPixels) {\n    if(syntheticOffsetPixels!=0.0f || gDLSS.fg) throw std::runtime_error(\"Warp-only: synthetic frames prohibited\");\n    sourceSlot %= kCaptureSlots;")
rep("d.allocatorFenceValues[allocatorIndex] = allocatorFenceValue;\n    if(fuseMotion)","d.allocatorFenceValues[allocatorIndex] = allocatorFenceValue;\n    if(d.latewarp.Ready()) {\n        auto& inputs=gDLSS.inputSets[gDLSS.ActiveInputSet()];\n        inputs.completionFence=d.frameFence;\n        inputs.completionValue=allocatorFenceValue;\n    }\n    if(fuseMotion)")
rep("d.v117Extrapolate=multiplier_!=1; // Off is native-only; all other modes predict forward.","d.v117Extrapolate=false; // No extrapolation or interpolation in this edition.")
start=s.index('        gLog.Write(std::wstring(L"NvFBC CUDA -> DX12 real frame -> ")')
end=s.index("        QueryPerformanceFrequency(&d.qpcFrequency);",start)
s=s[:start]+'        gLog.Write(L"NvFBC CUDA -> NvOFA CUDA 4x4 FAST -> native NGX Latewarp -> DX12. Frame generation OFF. Flat depth and estimated camera.");\n'+s[end:]
rep("{\n            std::wstring reason;\n            if (!focus_compat::Install(target, outputWindow, reason))","if(!standaloneLatewarp_) {\n            std::wstring reason;\n            if (!focus_compat::Install(target, outputWindow, reason))")
rep("d.nativeSizePresent=gNativeResolutionPresent && !frameWarpEnabled_ &&","d.nativeSizePresent=gNativeResolutionPresent && !frameWarpEnabled_ && !standaloneLatewarp_ &&")
rep("false,nvfbcEarly.CudaContext(),cudaRawPointers,nvfbcEarly.BufferWidth()*4u);","standaloneLatewarp_,nvfbcEarly.CudaContext(),cudaRawPointers,nvfbcEarly.BufferWidth()*4u);")
rep('if(!CreateSwapchain(outputWindow,lowLatency_,d,false)) throw std::runtime_error("Swapchain creation failed.");\n        if(!frameWarpEnabled_)','if(!CreateSwapchain(outputWindow,lowLatency_,d,false)) throw std::runtime_error("Swapchain creation failed.");\n        if(standaloneLatewarp_ && !InitRealFrameWarp(d)) throw std::runtime_error("Native NGX warp initialization failed");\n        if(!frameWarpEnabled_)')
rep("const bool directRawEligible=(!frameWarpEnabled_ || gDirectPostWarpColor) &&","const bool directRawEligible=!standaloneLatewarp_ && (!frameWarpEnabled_ || gDirectPostWarpColor) &&")
rep("V45 full-swapchain DLSS-G: optional per-frame backbuffer-subrect tag omitted; Streamline owns the intercepted swapchain.","Warp-only: no DLSS-G plugin, no custom extrapolation.")
rep("if(!frameWarpEnabled_)gLog.Write(d.independentColor?","if(!frameWarpEnabled_ && !standaloneLatewarp_)gLog.Write(d.independentColor?")
rep("if(!frameWarpEnabled_ || !running_) break;","if((!frameWarpEnabled_ && !standaloneLatewarp_) || !running_) break;")
rep("if(read!=UINT(-1) && read>=sizeof(RAWINPUT) &&\n           input.header.dwType==RIM_TYPEMOUSE","if(TargetForeground() && read!=UINT(-1) && read>=sizeof(RAWINPUT) &&\n           input.header.dwType==RIM_TYPEMOUSE")
b=s.encode("utf-8")
assert hashlib.sha256(b).hexdigest()=="3131c9b0e07f1e7c3ba4ec68587f97f6d5c52496a99552eb41f6b01e90dcbebb", hashlib.sha256(b).hexdigest()
p.write_bytes(b)
p=root/"source/pre_fg_warp.cpp"
s=p.read_text(encoding="utf-8").replace("NGX Latewarp evaluated on real frame before DLSS-G","NGX Latewarp evaluated on captured source frame; no frame generation")
b=s.encode("utf-8")
assert hashlib.sha256(b).hexdigest()=="c7ce7e5eea43d25b1f4b7bc98db0f74897370a66f0fb71ca7afbb79a8188478f"
p.write_bytes(b)
# Use the matching standalone main and warp source. The dormant extrapolation
# header remains the V133 version. The user-supplied runtime stays local.
p=root/"build-v64.cmd"
s=p.read_text(encoding="utf-8").replace("/GL ","").replace("/LTCG ","")
p.write_text(s,encoding="utf-8")
print("Standalone main.cpp and pre_fg_warp.cpp verified against supplied source. Build only; no runtime uploaded.")

# Bounded retry and explicit CUDA error reporting. No permission or backend changes.
def capture_change(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    assert s.count(before)==1,(file,before[:100],s.count(before))
    p.write_bytes(s.replace(before,after,1).encode('utf-8'))
capture_change('source/nvfbc_cuda_capture.cpp',
'''std::wstring NvFbcCudaCaptureBackend::NvResult(int r) const { return L"NvFBC result "+std::to_wstring(r); }''',
'''std::wstring NvFbcCudaCaptureBackend::NvResult(int r) const {
    std::wstring result=L"NvFBC result "+std::to_wstring(r);
    switch(r) {
        case -3: return result+L" (invalidated session)";
        case -4: return result+L" (protected content; driver blocked capture)";
        case -6: return result+L" (CUDA driver failure)";
        case -9: return result+L" (incompatible driver)";
        default: return result;
    }
}''')
capture_change('source/nvfbc_cuda_capture.cpp',
'''r=nvCreate_(&cp);if(r||!cp.object){e=L"NvFBC CUDA CreateEx failed: "+NvResult(r);return false;}object_=cp.object;''',
'''r=nvCreate_(&cp);if(r||!cp.object){
        e=L"NvFBC CUDA CreateEx failed: "+NvResult(r);
        using QueryInt=int(__stdcall*)(int*);
        int version=0,count=0;
        auto getVersion=Sym<QueryInt>(cudaDll_,"cuDriverGetVersion");
        auto getCount=Sym<QueryInt>(cudaDll_,"cuDeviceGetCount");
        if(getVersion&&getVersion(&version)==0)e+=L"; CUDA driver API="+std::to_wstring(version);
        if(getCount){const int cr=getCount(&count);e+=cr?L"; cuDeviceGetCount="+CuResult(cr):L"; CUDA devices="+std::to_wstring(count);}
        e+=L"; NvFBC SDK="+std::to_wstring(sdkVersion_)+L"; PID="+std::to_wstring(targetPid_);
        return false;
    }object_=cp.object;''')
capture_change('source/nvfbc_cuda_capture.cpp',
'''bool NvFbcCudaCaptureBackend::Preflight(LARGE_INTEGER& ts,std::wstring& e){if(!object_||!preflightBuffer_){e=L"CUDA NvFBC session unavailable.";return false;}if(!Push(e))return false;FrameInfo fi{};Grab gp{};gp.v=Ver(sizeof(gp),1);gp.flags=NVFBC_TOCUDA_NOFLAGS;gp.buffer=preflightBuffer_;gp.info=&fi;int r=fbcGrab_(object_,&gp);if(!r&&cuCtxSync_)cuCtxSync_();Pop();if(r){e=L"NvFBCCuda preflight grab failed: "+NvResult(r);return false;}width_=fi.w;height_=fi.h;bufferWidth_=fi.bw;lastSourcePid_=fi.pid;QueryPerformanceCounter(&ts);if(lastSourcePid_&&lastSourcePid_!=targetPid_){e=L"NvFBC CUDA PID preflight mismatch.";return false;}return width_&&height_&&bufferWidth_;}''',
'''bool NvFbcCudaCaptureBackend::Preflight(LARGE_INTEGER& ts,std::wstring& e) {
    e.clear();
    if(!object_||!preflightBuffer_) {e=L"CUDA NvFBC session unavailable.";return false;}
    if(!Push(e)) return false;
    FrameInfo fi{};Grab gp{};gp.v=Ver(sizeof(gp),1);
    gp.flags=NVFBC_TOCUDA_NOFLAGS;gp.buffer=preflightBuffer_;gp.info=&fi;
    const int r=fbcGrab_(object_,&gp);
    const int syncResult=(!r&&cuCtxSync_)?cuCtxSync_():0;
    Pop();
    if(r==-4||fi.protectedContent) {e=L"NvFBCCuda preflight grab failed: "+NvResult(-4);return false;}
    if(r||fi.recreate) {e=L"NvFBCCuda preflight grab failed: "+NvResult(r?r:-3)+L"; driver status="+std::to_wstring(fi.driverError);return false;}
    if(syncResult) {e=L"CUDA preflight synchronization failed: "+CuResult(syncResult);return false;}
    if(fi.pid&&fi.pid!=targetPid_) {e=L"NvFBC CUDA PID preflight mismatch.";return false;}
    if(!fi.w||!fi.h||fi.bw<fi.w||UINT64(fi.bw)*fi.h*4ull>maxBufferBytes_) {e=L"NvFBC returned invalid capture dimensions.";return false;}
    width_=fi.w;height_=fi.h;bufferWidth_=fi.bw;lastSourcePid_=fi.pid;
    QueryPerformanceCounter(&ts);return true;
}''')
capture_change('source/nvfbc_cuda_capture.cpp',
'''int r=fbcGrab_(object_,&gp);if(r){if(r==-3||fi.recreate)return NvFbcGrabResult::Recreate;if(r==-4||fi.protectedContent)return NvFbcGrabResult::Protected;''',
'''int r=fbcGrab_(object_,&gp);if(r==-4||fi.protectedContent)return NvFbcGrabResult::Protected;if(r||fi.recreate){if(r==-3||fi.recreate)return NvFbcGrabResult::Recreate;''')
capture_change('source/main.cpp',
'''        if(!nvfbcEarly.Init(selectedGamePid,nvfbcEarlyError))
            throw std::runtime_error(std::string("NvFBC CUDA PID initialization failed (compatible NVIDIA driver required): ")+std::string(nvfbcEarlyError.begin(),nvfbcEarlyError.end()));
        LARGE_INTEGER probeTimestamp{};
        if(!nvfbcEarly.Preflight(probeTimestamp,nvfbcEarlyError))
            throw std::runtime_error(std::string("NvFBC CUDA PID preflight failed before Streamline: ")+std::string(nvfbcEarlyError.begin(),nvfbcEarlyError.end()));''',
'''        // Retry only transient CUDA creation failures, never alter capture permissions.
        for(int attempt=0;;++attempt) {
            if(stop_||!IsWindow(target)) throw std::runtime_error("Capture startup cancelled.");
            if(nvfbcEarly.Init(selectedGamePid,nvfbcEarlyError)) break;
            gLog.Write(nvfbcEarlyError);
            if(attempt>=2||nvfbcEarlyError.find(L"NvFBC result -6")==std::wstring::npos)
                throw std::runtime_error(std::string("NvFBC CUDA PID initialization failed: ")+std::string(nvfbcEarlyError.begin(),nvfbcEarlyError.end()));
            Sleep(500u*static_cast<DWORD>(attempt+1));
        }
        LARGE_INTEGER probeTimestamp{};
        const ULONGLONG protectionDeadline=GetTickCount64()+12000ull;
        bool reportedProtection=false;
        for(;;) {
            if(stop_||!IsWindow(target)) throw std::runtime_error("Capture startup cancelled.");
            if(nvfbcEarly.Preflight(probeTimestamp,nvfbcEarlyError)) break;
            if(nvfbcEarlyError.find(L"NvFBC result -4")==std::wstring::npos||GetTickCount64()>=protectionDeadline)
                throw std::runtime_error(std::string("NvFBC CUDA PID preflight failed: ")+std::string(nvfbcEarlyError.begin(),nvfbcEarlyError.end()));
            if(!reportedProtection){gLog.Write(L"Protected content: waiting for driver to allow capture; no frame will be published.");reportedProtection=true;}
            Sleep(250);
        }''')
print('NvFBC startup recovery and CUDA diagnostics applied; no alternate capture or protection override.')

# Direct NGX warp-only mode does not use the Streamline interposer.
capture_change('source/dlss_bridge.cpp',
'''    if(nativeLatewarp) throw std::runtime_error("FG does not support Frame Warp.");''',
'''    if(nativeLatewarp) {
        // Use native OS exports, not Streamline's DXGI or D3D12 proxies.
        factory=&::CreateDXGIFactory1;
        createDevice=&::D3D12CreateDevice;
        log(L"Standalone NGX: native DXGI/D3D12, no Streamline runtime or DLSS-G.");
        return;
    }''')
capture_change('source/dlss_bridge.h',
'''    void BindDevice(ID3D12Device* d) {if(v132Runtime_)v124::Bind(d);else Check(setDevice(d),"slSetD3DDevice");}''',
'''    void BindDevice(ID3D12Device* d) {
        if(v132Runtime_) v124::Bind(d);
        else if(initialized && setDevice) Check(setDevice(d),"slSetD3DDevice");
        // Direct NGX binds its own native device in PreFgWarp::Initialize.
    }''')
capture_change('source/dlss_bridge.cpp',
'''    if(useFG || needWarpConfidence) throw std::runtime_error("FG supports custom extrapolation only.");''',
'''    if(useFG) throw std::runtime_error("Frame generation is disabled.");
    // Warp-only mode uses the existing motion and confidence resolve, not DLSS-G.
    if(needWarpConfidence && multiplier!=1)
        throw std::runtime_error("Standalone warp requires one present per source frame.");''')
capture_change('source/main.cpp',
'''        try { gDLSS.Load(false); } catch(const std::exception& e) {
            throw std::runtime_error(std::string("Streamline load failed after successful raw NvFBC preflight: ")+e.what());
        }''',
'''        try { gDLSS.Load(standaloneLatewarp_); } catch(const std::exception& e) {
            throw std::runtime_error(std::string("Presenter runtime initialization failed after successful raw NvFBC preflight: ")+e.what());
        }''')
capture_change('source/main.cpp',
'''            throw std::runtime_error("Present failed. Verify the driver and Streamline runtime.");''',
'''            throw std::runtime_error("Present failed. Verify the native D3D12 device and NGX runtime.");''')
print('Direct NGX mode no longer loads Streamline; motion and confidence input initialization enabled.')

# Add a genuine NvFBC display-head mode. Output must be on another extended
# monitor on the same GPU; the legacy capture API cannot reliably exclude FG.
capture_change('source/main.cpp','#include <d3d11_4.h>','#include <d3d11_4.h>\n#include <d3d9.h>')
capture_change('source/main.cpp','enum ControlId : int {',r'''// Tagged values live only in the selection box and engine command line.
constexpr uintptr_t kDisplayTag=0x100000000ull;
bool IsDisplayTarget(HWND h) {
    const auto v=reinterpret_cast<uintptr_t>(h);
    return v>=kDisplayTag && v<kDisplayTag+65536;
}
UINT DisplayOrdinal(HWND h) {return UINT(reinterpret_cast<uintptr_t>(h)-kDisplayTag);}
HWND DisplayToken(UINT ordinal) {return reinterpret_cast<HWND>(kDisplayTag+ordinal);}
bool SeparateDisplays(HMONITOR a,HMONITOR b) {
    MONITORINFO x{sizeof(x)},y{sizeof(y)};RECT overlap{};
    return a&&b&&a!=b&&GetMonitorInfoW(a,&x)&&GetMonitorInfoW(b,&y)&&
        !IntersectRect(&overlap,&x.rcMonitor,&y.rcMonitor);
}
bool DisplayPair(IDirect3D9Ex* d3d,UINT ordinal,HMONITOR& source,HMONITOR& output) {
    source=output=nullptr;
    if(!d3d||ordinal>=d3d->GetAdapterCount())return false;
    D3DADAPTER_IDENTIFIER9 id{};LUID luid{};
    if(FAILED(d3d->GetAdapterIdentifier(ordinal,0,&id))||id.VendorId!=0x10de||
       FAILED(d3d->GetAdapterLUID(ordinal,&luid)))return false;
    source=d3d->GetAdapterMonitor(ordinal);
    if(!source)return false;
    for(UINT j=0;j<d3d->GetAdapterCount();++j) {
        const auto m=d3d->GetAdapterMonitor(j);LUID other{};
        if(j!=ordinal&&SeparateDisplays(source,m)&&SUCCEEDED(d3d->GetAdapterLUID(j,&other))&&
           other.HighPart==luid.HighPart&&other.LowPart==luid.LowPart) {
            output=m;return true;
        }
    }
    return false;
}
std::wstring MonitorLabel(HMONITOR m) {
    MONITORINFOEXW mi{};mi.cbSize=sizeof(mi);
    if(!GetMonitorInfoW(m,reinterpret_cast<MONITORINFO*>(&mi)))return L"Unavailable display";
    return std::wstring(mi.szDevice)+L" "+std::to_wstring(mi.rcMonitor.right-mi.rcMonitor.left)+
        L"x"+std::to_wstring(mi.rcMonitor.bottom-mi.rcMonitor.top);
}
enum ControlId : int {''')
capture_change('source/main.cpp','    DWORD targetPid_{};\n    bool closeRequested_', '''    DWORD targetPid_{};
    bool displayCapture_{};
    UINT displayAdapter_{};
    HMONITOR displaySource_{},displayOutput_{};
    bool closeRequested_''')
capture_change('source/main.cpp','if(!IsWindow(engineTarget_)) {DestroyWindow(control_);return 4;}','if(!IsDisplayTarget(engineTarget_)&&!IsWindow(engineTarget_)) {DestroyWindow(control_);return 4;}')
capture_change('source/main.cpp','label(L"Window",18,17,80,22);','label(L"Window / display capture",18,17,400,22);')
capture_change('source/main.cpp','    EnumWindows(EnumWindowsProc, reinterpret_cast<LPARAM>(this));\n    const auto count=',r'''    EnumWindows(EnumWindowsProc, reinterpret_cast<LPARAM>(this));
    ComPtr<IDirect3D9Ex> d3d;
    if(SUCCEEDED(Direct3DCreate9Ex(D3D_SDK_VERSION,&d3d))) {
        for(UINT i=0;i<d3d->GetAdapterCount()&&i<65536;++i) {
            HMONITOR source{},output{};
            const bool pair=DisplayPair(d3d.Get(),i,source,output);
            if(!source)continue;
            const auto name=L"Display capture: "+MonitorLabel(source)+
                (pair?L" -> "+MonitorLabel(output):L" (needs second display)");
            const auto index=SendMessageW(targetCombo_,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(name.c_str()));
            if(index>=0)SendMessageW(targetCombo_,CB_SETITEMDATA,index,reinterpret_cast<LPARAM>(DisplayToken(i)));
        }
    }
    const auto count=''')
capture_change('source/main.cpp','bool App::TargetForeground() const {\n    if (!target_',r'''bool App::TargetForeground() const {
    if(displayCapture_) {
        HWND fg=GetForegroundWindow();
        return SeparateDisplays(displaySource_,displayOutput_)&&fg&&
            MonitorFromWindow(fg,MONITOR_DEFAULTTONULL)==displaySource_;
    }
    if (!target_''')
capture_change('source/main.cpp','    target_=target;\n    GetWindowThreadProcessId(target_,&targetPid_);\n    targetProcess_=OpenProcess(SYNCHRONIZE,FALSE,targetPid_);',r'''    target_=displayCapture_?GetDesktopWindow():target;
    targetPid_=0;
    if(!displayCapture_) {
        GetWindowThreadProcessId(target_,&targetPid_);
        targetProcess_=OpenProcess(SYNCHRONIZE,FALSE,targetPid_);
    }''')
capture_change('source/main.cpp','SetWindowTextW(status_, L"Select the game window first.");','SetWindowTextW(status_, L"Select a window or display first.");')
capture_change('source/main.cpp','''    HWND target = reinterpret_cast<HWND>(SendMessageW(targetCombo_, CB_GETITEMDATA, selected, 0));
    if (!IsWindow(target)) {''',r'''    HWND selection=reinterpret_cast<HWND>(SendMessageW(targetCombo_,CB_GETITEMDATA,selected,0));
    displayCapture_=IsDisplayTarget(selection);
    displaySource_=displayOutput_=nullptr;
    displayAdapter_=0;
    if(displayCapture_) {
        displayAdapter_=DisplayOrdinal(selection);
        ComPtr<IDirect3D9Ex> d3d;
        if(FAILED(Direct3DCreate9Ex(D3D_SDK_VERSION,&d3d))||
           !DisplayPair(d3d.Get(),displayAdapter_,displaySource_,displayOutput_)) {
            SetWindowTextW(status_,L"Display mode requires two extended displays on the NVIDIA GPU. Use window mode for one screen.");
            return;
        }
    }
    HWND target=displayCapture_?GetDesktopWindow():selection;
    if (!IsWindow(target)) {''')
capture_change('source/main.cpp','    GetWindowThreadProcessId(target,&targetPid);\n    if(!targetPid) {','    if(!displayCapture_)GetWindowThreadProcessId(target,&targetPid);\n    if(!displayCapture_&&!targetPid) {')
capture_change('source/main.cpp','StartEngineProcess(target,static_cast<UINT>(selectedMultiplier));','StartEngineProcess(selection,static_cast<UINT>(selectedMultiplier));')
capture_change('source/main.cpp','    targetProcess_=OpenProcess(SYNCHRONIZE,FALSE,targetPid_);\n    if (!CreatePresenter','    if(!displayCapture_)targetProcess_=OpenProcess(SYNCHRONIZE,FALSE,targetPid_);\n    if (!CreatePresenter')
capture_change('source/main.cpp','if(v130WarpEnabled_ || ((frameWarpEnabled_ || standaloneLatewarp_) && gDedicatedMouseThread) || v118Mouse) {','if(!displayCapture_ && (v130WarpEnabled_ || ((frameWarpEnabled_ || standaloneLatewarp_) && gDedicatedMouseThread) || v118Mouse)) {')
capture_change('source/main.cpp','HMONITOR monitor = MonitorFromWindow(target, MONITOR_DEFAULTTOPRIMARY);','HMONITOR monitor = displayCapture_?displayOutput_:MonitorFromWindow(target, MONITOR_DEFAULTTOPRIMARY);')
capture_change('source/main.cpp','    if (IsIconic(target)) ShowWindow(target, SW_RESTORE); else ShowWindow(target, SW_SHOW);','    if(!displayCapture_) {if (IsIconic(target)) ShowWindow(target, SW_RESTORE); else ShowWindow(target, SW_SHOW);}')
capture_change('source/main.cpp','    SetForegroundWindow(target);\n    gLog.Write','    if(!displayCapture_)SetForegroundWindow(target);\n    gLog.Write')
capture_change('source/main.cpp','void App::ToggleFullscreen() {\n    if (!presenter_) return;','void App::ToggleFullscreen() {\n    if (!presenter_||displayCapture_) return;')
capture_change('source/main.cpp','HMONITOR sourceMonitor = MonitorFromWindow(target, MONITOR_DEFAULTTOPRIMARY);','HMONITOR sourceMonitor = displayCapture_?displaySource_:MonitorFromWindow(target, MONITOR_DEFAULTTOPRIMARY);')
capture_change('source/main.cpp','        DWORD selectedGamePid=0; GetWindowThreadProcessId(target,&selectedGamePid);\n        if(!selectedGamePid) throw std::runtime_error("Could not resolve the selected game\\\'s process ID.");'.replace("\\'","'"),'''        DWORD selectedGamePid=0;
        if(!displayCapture_)GetWindowThreadProcessId(target,&selectedGamePid);
        if(!displayCapture_&&!selectedGamePid) throw std::runtime_error("Could not resolve the selected game's process ID.");''')
capture_change('source/main.cpp','nvfbcEarly.Init(selectedGamePid,nvfbcEarlyError)','nvfbcEarly.Init(selectedGamePid,nvfbcEarlyError,displayCapture_,displayAdapter_)')
capture_change('source/main.cpp','if(nvfbcEarly.LastSourcePid()!=0 && nvfbcEarly.LastSourcePid()!=selectedGamePid)','if(!displayCapture_ && nvfbcEarly.LastSourcePid()!=0 && nvfbcEarly.LastSourcePid()!=selectedGamePid)')
capture_change('source/main.cpp','        const uint32_t initialBufferWidth=nvfbcEarly.BufferWidth();',r'''        if(displayCapture_) {
            MONITORINFO mi{sizeof(mi)};
            if(!SeparateDisplays(displaySource_,displayOutput_)||!GetMonitorInfoW(displaySource_,&mi)||
               width!=UINT(mi.rcMonitor.right-mi.rcMonitor.left)||
               height!=UINT(mi.rcMonitor.bottom-mi.rcMonitor.top))
                throw std::runtime_error("NvFBC display dimensions or topology mismatch. Stop and refresh displays.");
        }
        const uint32_t initialBufferWidth=nvfbcEarly.BufferWidth();''')
p=root/'source/main.cpp'
s=p.read_text(encoding='utf-8')
needle='observedPid && observedPid!=nvfbc.TargetPid()'
assert s.count(needle)==2
s=s.replace(needle,'nvfbc.TargetPid() && observedPid && observedPid!=nvfbc.TargetPid()')
needle='if(observedPid&&observedPid!=nvfbc.TargetPid())'
assert s.count(needle)==1
s=s.replace(needle,'if(nvfbc.TargetPid()&&observedPid&&observedPid!=nvfbc.TargetPid())')
p.write_bytes(s.encode('utf-8'))
capture_change('source/main.cpp','(foreground==target||foreground==outputWindow||GetAncestor(foreground,GA_ROOT)==target);','(displayCapture_?TargetForeground():(foreground==target||foreground==outputWindow||GetAncestor(foreground,GA_ROOT)==target));')
capture_change('source/main.cpp','if(IsIconic(target)||(currentForeground!=target&&currentForeground!=outputWindow&&GetAncestor(currentForeground,GA_ROOT)!=target)) {','if(displayCapture_?!TargetForeground():(IsIconic(target)||(currentForeground!=target&&currentForeground!=outputWindow&&GetAncestor(currentForeground,GA_ROOT)!=target))) {')
capture_change('source/main.cpp','                if(!stop_) {\n                    DWORD currentPid=0;','                if(!stop_&&displayCapture_&&!SeparateDisplays(displaySource_,displayOutput_))RequestStop();\n                if(!stop_&&!displayCapture_) {\n                    DWORD currentPid=0;')
capture_change('source/main.cpp','            if(!stop_ && target_) {\n                DWORD currentPid=0;','            if(!stop_&&displayCapture_&&!SeparateDisplays(displaySource_,displayOutput_)){RequestStop();return 0;}\n            if(!stop_ && target_ && !displayCapture_) {\n                DWORD currentPid=0;')
capture_change('source/main.cpp','    case WM_HOTKEY:\n','    case WM_DISPLAYCHANGE:\n        if(running_&&displayCapture_)RequestStop();\n        else if(!engineMode_&&!running_)RefreshTargets();\n        return 0;\n    case WM_HOTKEY:\n')
capture_change('source/nvfbc_cuda_capture.h','bool Init(DWORD targetPid, std::wstring& error);','bool Init(DWORD targetPid, std::wstring& error, bool displayMode=false, UINT adapterIndex=0);')
capture_change('source/nvfbc_cuda_capture.h','    DWORD targetPid_{};','    DWORD targetPid_{};\n    bool displayMode_{};\n    UINT adapterIndex_{};')
capture_change('source/nvfbc_cuda_capture.cpp','st.adapter=0;ps.v=Ver(sizeof(ps),1);st.priv=&ps;st.privSize=sizeof(ps);','st.adapter=adapterIndex_;ps.v=Ver(sizeof(ps),1);if(!displayMode_){st.priv=&ps;st.privSize=sizeof(ps);}')
capture_change('source/nvfbc_cuda_capture.cpp','cp.adapter=0;NvU32 compat[4]{};','cp.adapter=adapterIndex_;NvU32 compat[4]{};')
capture_change('source/nvfbc_cuda_capture.cpp','pp.pid=targetPid_;cp.priv2=&pp;cp.priv2Size=sizeof(pp);','pp.pid=targetPid_;if(!displayMode_){cp.priv2=&pp;cp.priv2Size=sizeof(pp);}')
capture_change('source/nvfbc_cuda_capture.cpp','bool NvFbcCudaCaptureBackend::Init(DWORD pid,std::wstring& e){Shutdown();targetPid_=pid;if(!pid){','bool NvFbcCudaCaptureBackend::Init(DWORD pid,std::wstring& e,bool displayMode,UINT adapterIndex){Shutdown();targetPid_=pid;displayMode_=displayMode;adapterIndex_=adapterIndex;if(!displayMode_&&!pid){')
capture_change('source/nvfbc_cuda_capture.cpp','if(fi.pid&&fi.pid!=targetPid_)','if(!displayMode_&&fi.pid&&fi.pid!=targetPid_)')
capture_change('build-v64.cmd','/SUBSYSTEM:WINDOWS d3d12.lib','/SUBSYSTEM:WINDOWS d3d9.lib d3d12.lib')
print('NvFBC display-head selection enabled, with separate extended display output; no change to driver content protection or frame generation.')

# Experimental same-monitor display mode. Do not circumvent protected-content
# results. WDA is a request to Windows, not proof that NvFBC excludes the HWND.
capture_change('source/main.cpp',
'''    return false;
}
std::wstring MonitorLabel(HMONITOR m)''',
'''    // No second extended head: request same-monitor capture exclusion.
    output=source;
    return true;
}
bool ValidDisplayRoute(HMONITOR source,HMONITOR output) {
    if(source&&source==output) {
        MONITORINFO mi{sizeof(mi)};
        return GetMonitorInfoW(source,&mi)!=FALSE;
    }
    return SeparateDisplays(source,output);
}
std::wstring MonitorLabel(HMONITOR m)''')
capture_change('source/main.cpp',
'''(pair?L" -> "+MonitorLabel(output):L" (needs second display)")''',
'''(pair?(source==output?L" (single screen, experimental)":L" -> "+MonitorLabel(output)):L" (unavailable)")''')
capture_change('source/main.cpp',
'''SetWindowTextW(status_,L"Display mode requires two extended displays on the NVIDIA GPU. Use window mode for one screen.");''',
'''SetWindowTextW(status_,L"Could not resolve an NVIDIA display. Refresh and select a connected display.");''')
p=root/'source/main.cpp'
s=p.read_text(encoding='utf-8')
needle='SeparateDisplays(displaySource_,displayOutput_)'
assert s.count(needle)==4,(needle,s.count(needle))
s=s.replace(needle,'ValidDisplayRoute(displaySource_,displayOutput_)')
p.write_bytes(s.encode('utf-8'))
capture_change('source/main.cpp',
'''    // NvFBC-only build: do not mark the presenter as capture-protected.
    // WDA_EXCLUDEFROMCAPTURE makes NvFBC report NVFBC_ERROR_PROTECTED_CONTENT.
    ShowWindow(presenter_, SW_HIDE);''',
'''    // Experimental same-monitor mode: Windows must accept the exclusion request.
    // Some NvFBC drivers still return protected content; stop if that happens.
    // This does not establish that NvFBC honors the exclusion.
    if(displayCapture_ && displaySource_==displayOutput_) {
        constexpr DWORD kExcludeFromCapture=0x00000011;
        DWORD affinity=0;
        if(!SetWindowDisplayAffinity(presenter_,kExcludeFromCapture)||
           !GetWindowDisplayAffinity(presenter_,&affinity)||affinity!=kExcludeFromCapture) {
            gLog.Write(L"Single-display NvFBC: presenter exclusion unavailable.");
            DestroyWindow(presenter_); presenter_=nullptr; return false;
        }
        gLog.Write(L"Experimental single-display NvFBC: Windows accepted presenter exclusion; driver support unverified.");
    }
    ShowWindow(presenter_, SW_HIDE);''')
capture_change('source/main.cpp',
'''            if(nvfbcEarlyError.find(L"NvFBC result -4")==std::wstring::npos||GetTickCount64()>=protectionDeadline)''',
'''            if(displayCapture_&&displaySource_==displayOutput_&&nvfbcEarlyError.find(L"NvFBC result -4")!=std::wstring::npos)
                throw std::runtime_error("Single-display NvFBC rejected capture as protected. Presenter exclusion is incompatible on this driver or protected content is present. Use window capture or a separate display.");
            if(nvfbcEarlyError.find(L"NvFBC result -4")==std::wstring::npos||GetTickCount64()>=protectionDeadline)''')
capture_change('source/main.cpp',
'''if(gr==NvFbcGrabResult::Protected){if(workerControlEvent_)WaitForSingleObject(workerControlEvent_,250);continue;}''',
'''if(gr==NvFbcGrabResult::Protected){
                            if(displayCapture_&&displaySource_==displayOutput_)
                                throw std::runtime_error("Single-display NvFBC capture rejected as protected. Use window capture or a separate display.");
                            if(workerControlEvent_)WaitForSingleObject(workerControlEvent_,250);continue;
                        }''')
capture_change('source/main.cpp',
'''                    const DWORD observedPid=captured.pid;''',
'''                    const DWORD observedPid=captured.pid;
                    if(displayCapture_&&displaySource_==displayOutput_&&observedPid==GetCurrentProcessId())
                        throw std::runtime_error("NvFBC reported our own presenter as source. Single-display capture stopped to prevent feedback.");''')
print('Experimental single-display NvFBC mode: exclusion requested; protection and identified self-capture stop the session. Runtime compatibility not verified.')

# Explicit same-display WGC mode. NvFBC cannot reliably honor capture exclusion.
# WGC uses D3D11 -> CUDA registered texture -> existing CUDA/DX12 shared buffer.
capture_change('source/main.cpp','L" (single screen, experimental)"','L" (WGC, single screen)"')
capture_change('source/main.cpp','''        gLog.Write(L"Experimental single-display NvFBC: Windows accepted presenter exclusion; driver support unverified.");''','''        gLog.Write(L"Single-display WGC: Windows accepted presenter exclusion.");''')
capture_change('source/main.cpp','L"Single-display NvFBC: presenter exclusion unavailable."','L"Single-display WGC: presenter exclusion unavailable."')
capture_change('source/main.cpp','nvfbcEarly.Init(selectedGamePid,nvfbcEarlyError,displayCapture_,displayAdapter_)','nvfbcEarly.Init(selectedGamePid,nvfbcEarlyError,displayCapture_,displayAdapter_,displayCapture_&&displaySource_==displayOutput_?displaySource_:nullptr)')
capture_change('source/main.cpp','HMONITOR sourceMonitor = MonitorFromWindow(target, MONITOR_DEFAULTTOPRIMARY);','HMONITOR sourceMonitor = displayCapture_?displaySource_:MonitorFromWindow(target, MONITOR_DEFAULTTOPRIMARY);') if 'HMONITOR sourceMonitor = MonitorFromWindow(target, MONITOR_DEFAULTTOPRIMARY);' in (root/'source/main.cpp').read_text(encoding='utf-8') else None
capture_change('source/main.cpp','''        gLog.Write(L"NvFBC CUDA -> NvOFA CUDA 4x4 FAST -> native NGX Latewarp -> DX12. Frame generation OFF. Flat depth and estimated camera.");''','''        gLog.Write(displayCapture_&&displaySource_==displayOutput_?
            L"WGC monitor -> D3D11/CUDA interop -> NvOFA -> native NGX Latewarp. FG OFF. Flat depth and estimated camera.":
            L"NvFBC CUDA -> NvOFA CUDA 4x4 FAST -> native NGX Latewarp -> DX12. Frame generation OFF. Flat depth and estimated camera.");''')
# Do not display the old NvFBC error when WGC is the selected backend.
capture_change('source/main.cpp','''"NvFBC CUDA PID initialization failed: "''','''"Capture initialization failed: "''')
capture_change('source/main.cpp','''"NvFBC CUDA PID preflight failed: "''','''"Capture preflight failed: "''')
capture_change('source/main.cpp','''"NvFBC CUDA grab failed/recreate required: "''','''"Capture failed/recreate required: "''')
# WGC is deliberately selected only on the same monitor. No silent fallback.
capture_change('source/nvfbc_cuda_capture.h','''bool Init(DWORD targetPid, std::wstring& error, bool displayMode=false, UINT adapterIndex=0);''','''bool Init(DWORD targetPid, std::wstring& error, bool displayMode=false, UINT adapterIndex=0, HMONITOR wgcMonitor=nullptr);''')
capture_change('source/nvfbc_cuda_capture.h','''    bool Load(std::wstring& error);''','''    struct WgcState;
    WgcState* wgc_{};
    HMONITOR wgcMonitor_{};
    bool CreateWgc(std::wstring& error);
    NvFbcGrabResult GrabWgc(uint64_t pointer, bool preflight, std::wstring& error);
    void ReleaseWgc();
    bool Load(std::wstring& error);''')
capture_change('source/nvfbc_cuda_capture.cpp','''#include <sstream>''','''#include <sstream>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <roapi.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>''')
capture_change('source/nvfbc_cuda_capture.cpp','''std::wstring NvFbcCudaCaptureBackend::NvResult(int r) const''',r'''struct NvFbcCudaCaptureBackend::WgcState {
    winrt::com_ptr<ID3D11Device> device;
    winrt::com_ptr<ID3D11DeviceContext> context;
    winrt::com_ptr<ID3D11Texture2D> transfer;
    winrt::Windows::Graphics::Capture::GraphicsCaptureItem item{nullptr};
    winrt::Windows::Graphics::Capture::Direct3D11CaptureFramePool pool{nullptr};
    winrt::Windows::Graphics::Capture::GraphicsCaptureSession session{nullptr};
    void* resource{};
    int ordinal{};
    bool retained{}, apartment{}, producerApartment{};
    using DeviceGet=int(__stdcall*)(int*,IDXGIAdapter*);
    using Retain=int(__stdcall*)(void**,int);
    using Release=int(__stdcall*)(int);
    using Register=int(__stdcall*)(void**,ID3D11Resource*,unsigned);
    using Unregister=int(__stdcall*)(void*);
    using Map=int(__stdcall*)(unsigned,void**,void*);
    using Array=int(__stdcall*)(void**,void*,unsigned,unsigned);
    using Copy=int(__stdcall*)(const void*);
    Release release{};
    Unregister unregister{};
    Map map{},unmap{};
    Array array{};
    Copy copy{};
};

bool NvFbcCudaCaptureBackend::CreateWgc(std::wstring& e) {
    using namespace winrt;
    using namespace Windows::Graphics::Capture;
    using namespace Windows::Graphics::DirectX;
    wgc_=new WgcState;
    auto& w=*wgc_;
    try {
        HRESULT hr=RoInitialize(RO_INIT_MULTITHREADED);
        if(FAILED(hr)&&hr!=RPC_E_CHANGED_MODE)check_hresult(hr);
        w.apartment=SUCCEEDED(hr);
        if(!GraphicsCaptureSession::IsSupported()) {e=L"WGC is unavailable on this system.";return false;}
        com_ptr<IDXGIFactory1> factory;
        check_hresult(CreateDXGIFactory1(IID_PPV_ARGS(factory.put())));
        com_ptr<IDXGIAdapter1> selected;
        for(UINT a=0;!selected;++a) {
            com_ptr<IDXGIAdapter1> adapter;
            if(factory->EnumAdapters1(a,adapter.put())==DXGI_ERROR_NOT_FOUND)break;
            if(!adapter)break;
            for(UINT o=0;;++o) {
                com_ptr<IDXGIOutput> output;
                if(adapter->EnumOutputs(o,output.put())==DXGI_ERROR_NOT_FOUND)break;
                if(!output)break;
                DXGI_OUTPUT_DESC desc{};
                if(SUCCEEDED(output->GetDesc(&desc))&&desc.Monitor==wgcMonitor_) {selected=adapter;break;}
            }
        }
        if(!selected){e=L"WGC monitor adapter not found.";return false;}
        DXGI_ADAPTER_DESC1 ad{};check_hresult(selected->GetDesc1(&ad));
        if(ad.VendorId!=0x10de){e=L"WGC monitor must be connected to the NVIDIA GPU.";return false;}
        check_hresult(D3D11CreateDevice(selected.get(),D3D_DRIVER_TYPE_UNKNOWN,nullptr,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,nullptr,0,D3D11_SDK_VERSION,w.device.put(),nullptr,w.context.put()));
        auto getDevice=Sym<WgcState::DeviceGet>(cudaDll_,"cuD3D11GetDevice");
        auto retain=Sym<WgcState::Retain>(cudaDll_,"cuDevicePrimaryCtxRetain");
        w.release=Sym<WgcState::Release>(cudaDll_,"cuDevicePrimaryCtxRelease_v2","cuDevicePrimaryCtxRelease");
        auto reg=Sym<WgcState::Register>(cudaDll_,"cuGraphicsD3D11RegisterResource");
        w.unregister=Sym<WgcState::Unregister>(cudaDll_,"cuGraphicsUnregisterResource");
        w.map=Sym<WgcState::Map>(cudaDll_,"cuGraphicsMapResources");
        w.unmap=Sym<WgcState::Map>(cudaDll_,"cuGraphicsUnmapResources");
        w.array=Sym<WgcState::Array>(cudaDll_,"cuGraphicsSubResourceGetMappedArray");
        w.copy=Sym<WgcState::Copy>(cudaDll_,"cuMemcpy2D_v2","cuMemcpy2D");
        if(!getDevice||!retain||!w.release||!reg||!w.unregister||!w.map||!w.unmap||!w.array||!w.copy||!cuCtxSync_){
            e=L"WGC CUDA/D3D11 interop functions unavailable.";return false;
        }
        int cr=getDevice(&w.ordinal,selected.get());
        if(!cr)cr=retain(&cudaContext_,w.ordinal);
        if(cr||!cudaContext_){e=L"WGC CUDA context initialization: "+CuResult(cr);return false;}
        w.retained=true;
        auto interop=get_activation_factory<GraphicsCaptureItem,IGraphicsCaptureItemInterop>();
        check_hresult(interop->CreateForMonitor(wgcMonitor_,guid_of<GraphicsCaptureItem>(),put_abi(w.item)));
        auto size=w.item.Size();
        if(size.Width<=0||size.Height<=0||size.Width>4096||size.Height>4096) {e=L"WGC unsupported monitor dimensions.";return false;}
        width_=UINT(size.Width);height_=UINT(size.Height);
        bufferWidth_=(width_+63u)&~63u;
        maxBufferBytes_=UINT64(bufferWidth_)*height_*4;
        D3D11_TEXTURE2D_DESC td{};
        td.Width=width_;td.Height=height_;td.MipLevels=td.ArraySize=1;
        td.Format=DXGI_FORMAT_B8G8R8A8_UNORM;td.SampleDesc.Count=1;td.Usage=D3D11_USAGE_DEFAULT;
        check_hresult(w.device->CreateTexture2D(&td,nullptr,w.transfer.put()));
        if(!Push(e))return false;
        cr=reg(&w.resource,w.transfer.get(),0);
        if(!cr)cr=cuMemAlloc_(&preflightBuffer_,static_cast<size_t>(maxBufferBytes_));
        Pop();
        if(cr){e=L"WGC CUDA texture registration/allocation failed: "+CuResult(cr);return false;}
        com_ptr<::IInspectable> inspectable;
        auto dxgi=w.device.as<IDXGIDevice>();
        check_hresult(CreateDirect3D11DeviceFromDXGIDevice(dxgi.get(),inspectable.put()));
        auto device=inspectable.as<Direct3D11::IDirect3DDevice>();
        w.pool=Direct3D11CaptureFramePool::CreateFreeThreaded(device,DirectXPixelFormat::B8G8R8A8UIntNormalized,2,size);
        w.session=w.pool.CreateCaptureSession(w.item);
        w.session.IsCursorCaptureEnabled(false);
        // Keep the OS capture indicator and system privacy controls intact.
        w.session.StartCapture();
        return true;
    } catch(winrt::hresult_error const& ex) {e=L"WGC initialization: "+std::wstring(ex.message().c_str());return false;}
    catch(...) {e=L"WGC initialization failed.";return false;}
}
NvFbcGrabResult NvFbcCudaCaptureBackend::GrabWgc(uint64_t pointer,bool preflight,std::wstring& e) {
    using namespace winrt;
    using namespace Windows::Graphics::Capture;
    auto& w=*wgc_;
    try {
        const auto deadline=GetTickCount64()+(preflight?2500ull:40ull);
        Direct3D11CaptureFrame frame{nullptr};
        do {
            frame=w.pool.TryGetNextFrame();
            if(frame)break;
            Sleep(1);
        } while(GetTickCount64()<deadline);
        if(!frame) {e=L"WGC waiting for a new display frame.";return NvFbcGrabResult::Timeout;}
        auto newer=w.pool.TryGetNextFrame();
        if(newer){frame.Close();frame=std::move(newer);}
        auto size=frame.ContentSize();
        if(size.Width!=int(width_)||size.Height!=int(height_)){
            e=L"WGC display dimensions changed. Stop and restart.";return NvFbcGrabResult::Recreate;
        }
        auto access=frame.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
        com_ptr<ID3D11Texture2D> source;
        check_hresult(access->GetInterface(IID_PPV_ARGS(source.put())));
        w.context->CopyResource(w.transfer.get(),source.get());
        w.context->Flush();
        int cr=w.map(1,&w.resource,nullptr);
        if(cr){e=L"WGC CUDA map failed: "+CuResult(cr);return NvFbcGrabResult::Fatal;}
        void* array=nullptr;
        cr=w.array(&array,w.resource,0,0);
        if(!cr) {
            Memcpy2D copy{};copy.srcMemoryType=3;copy.srcArray=array;
            copy.dstMemoryType=2;copy.dstDevice=pointer;copy.dstPitch=size_t(bufferWidth_)*4;
            copy.WidthInBytes=size_t(width_)*4;copy.Height=height_;
            cr=w.copy(&copy);
        }
        const int unmapResult=w.unmap(1,&w.resource,nullptr);
        if(!cr)cr=unmapResult;
        if(!cr)cr=cuCtxSync_();
        frame.Close();
        if(cr){e=L"WGC CUDA transfer failed: "+CuResult(cr);return NvFbcGrabResult::Fatal;}
        lastSourcePid_=0;return NvFbcGrabResult::Frame;
    } catch(winrt::hresult_error const& ex) {e=L"WGC capture: "+std::wstring(ex.message().c_str());return NvFbcGrabResult::Fatal;}
    catch(...) {e=L"WGC capture failed.";return NvFbcGrabResult::Fatal;}
}
void NvFbcCudaCaptureBackend::ReleaseWgc() {
    if(!wgc_)return;
    auto& w=*wgc_;
    try {if(w.session)w.session.Close();if(w.pool)w.pool.Close();}catch(...){}
    if(w.resource&&cudaContext_){std::wstring error;if(Push(error)){w.unregister(w.resource);Pop();}}
    if(w.retained&&w.release)w.release(w.ordinal);
    bool apartment=w.apartment;
    delete wgc_;wgc_=nullptr;wgcMonitor_=nullptr;
    if(apartment)RoUninitialize();
}

std::wstring NvFbcCudaCaptureBackend::NvResult(int r) const''')
capture_change('source/nvfbc_cuda_capture.cpp','''    nvfbcDll_=LoadLibraryW(L"NvFBC64.dll"); if(!nvfbcDll_)''','''    if(!wgcMonitor_) {
    nvfbcDll_=LoadLibraryW(L"NvFBC64.dll"); if(!nvfbcDll_)''')
capture_change('source/nvfbc_cuda_capture.cpp','''    cudaDll_=LoadLibraryW(L"nvcuda.dll");''','''    }
    cudaDll_=LoadLibraryW(L"nvcuda.dll");''')
capture_change('source/nvfbc_cuda_capture.cpp','''bool NvFbcCudaCaptureBackend::Init(DWORD pid,std::wstring& e,bool displayMode,UINT adapterIndex){Shutdown();targetPid_=pid;displayMode_=displayMode;adapterIndex_=adapterIndex;if(!displayMode_&&!pid){e=L"Invalid target PID.";return false;}if(!Load(e))return false;if(!CreateSession(e)){Shutdown();return false;}return true;}''','''bool NvFbcCudaCaptureBackend::Init(DWORD pid,std::wstring& e,bool displayMode,UINT adapterIndex,HMONITOR wgcMonitor){Shutdown();targetPid_=pid;displayMode_=displayMode;adapterIndex_=adapterIndex;wgcMonitor_=wgcMonitor;if(!displayMode_&&!pid){e=L"Invalid target PID.";return false;}if(!Load(e)){Shutdown();return false;}if(wgcMonitor_?!CreateWgc(e):!CreateSession(e)){Shutdown();return false;}return true;}''')
capture_change('source/nvfbc_cuda_capture.cpp','''    e.clear();
    if(!object_||!preflightBuffer_)''','''    e.clear();
    if(wgc_) {
        if(!Push(e))return false;
        const auto result=GrabWgc(preflightBuffer_,true,e);
        Pop();
        if(result!=NvFbcGrabResult::Frame)return false;
        QueryPerformanceCounter(&ts);return true;
    }
    if(!object_||!preflightBuffer_)''')
capture_change('source/nvfbc_cuda_capture.cpp','''bool NvFbcCudaCaptureBackend::EnterProducerThread(std::wstring& e){if(producerContextCurrent_)return true;if(!Push(e))return false;producerContextCurrent_=true;return true;}
void NvFbcCudaCaptureBackend::LeaveProducerThread(){if(producerContextCurrent_){Pop();producerContextCurrent_=false;}}''','''bool NvFbcCudaCaptureBackend::EnterProducerThread(std::wstring& e){
    if(producerContextCurrent_)return true;
    if(wgc_){HRESULT hr=RoInitialize(RO_INIT_MULTITHREADED);if(FAILED(hr)&&hr!=RPC_E_CHANGED_MODE){e=L"WGC producer COM initialization failed.";return false;}wgc_->producerApartment=SUCCEEDED(hr);}
    if(!Push(e)){if(wgc_&&wgc_->producerApartment){RoUninitialize();wgc_->producerApartment=false;}return false;}
    producerContextCurrent_=true;return true;
}
void NvFbcCudaCaptureBackend::LeaveProducerThread(){if(producerContextCurrent_){Pop();producerContextCurrent_=false;}if(wgc_&&wgc_->producerApartment){RoUninitialize();wgc_->producerApartment=false;}}''')
capture_change('source/nvfbc_cuda_capture.cpp','''FrameInfo fi{};Grab gp{};gp.v=Ver(sizeof(gp),1);gp.flags=nowait?NVFBC_TOCUDA_NOWAIT:NVFBC_TOCUDA_NOFLAGS;gp.buffer=(directBytes_&&!paddedCapture_)?directOfaPointers_[slot]:slotPointers_[slot];gp.info=&fi;int r=fbcGrab_(object_,&gp);''','''FrameInfo fi{};Grab gp{};gp.v=Ver(sizeof(gp),1);gp.flags=nowait?NVFBC_TOCUDA_NOWAIT:NVFBC_TOCUDA_NOFLAGS;gp.buffer=(directBytes_&&!paddedCapture_)?directOfaPointers_[slot]:slotPointers_[slot];gp.info=&fi;int r=0;
    if(wgc_){const auto status=GrabWgc(gp.buffer,false,e);if(status!=NvFbcGrabResult::Frame)return status;fi.w=width_;fi.h=height_;fi.bw=bufferWidth_;fi.pid=0;}
    else r=fbcGrab_(object_,&gp);''')
capture_change('source/nvfbc_cuda_capture.cpp','''    ReleaseSession(); if(cudaDll_)''','''    ReleaseWgc(); wgcMonitor_=nullptr;
    ReleaseSession(); if(cudaDll_)''')
capture_change('build-v64.cmd','''d3d9.lib d3d12.lib''','''runtimeobject.lib d3d9.lib d3d12.lib''')
print('WGC monitor backend selected only for single display; uses GPU-only CUDA interop with one additional D3D11 copy. No protected capture bypass.')
