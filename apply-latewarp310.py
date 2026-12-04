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


# Original native NGX / NvFBC PID build: automatically rebuild after a
# capture footprint change. Keep the GPU bounds checks; never reuse stale
# dimensions, signal an invalid frame, or restart on protected content.
capture_change('source/main.cpp',
'''    ULONGLONG engineStopTick_{};''',
'''    ULONGLONG engineStopTick_{};
    ULONGLONG captureRebuildEpoch_{};
    unsigned captureRebuildCount_{};''')
capture_change('source/main.cpp',
'''    const bool expected=stop_.load(std::memory_order_acquire);
    const bool gameClosed=target_ && (!IsWindow(target_) ||
        (targetProcess_ && WaitForSingleObject(targetProcess_,0)==WAIT_OBJECT_0));''',
'''    const bool expected=stop_.load(std::memory_order_acquire);
    const HWND restartTarget=target_;
    const DWORD restartPid=targetPid_;
    DWORD currentPid=0;
    if(restartTarget) GetWindowThreadProcessId(restartTarget,&currentPid);
    const auto detail=ReadEngineError(engineStopEventName_);
    const bool gameClosed=target_ && (!IsWindow(target_) ||
        (targetProcess_ && WaitForSingleObject(targetProcess_,0)==WAIT_OBJECT_0));
    const bool dimensionsChanged=detail.find(L"FG_CAPTURE_LAYOUT_CHANGED")!=std::wstring::npos;
    const auto now=GetTickCount64();
    if(captureRebuildEpoch_==0 || now-captureRebuildEpoch_>30000ull) {
        captureRebuildEpoch_=now;captureRebuildCount_=0;
    }
    const bool retry=dimensionsChanged&&!expected&&!closeRequested_&&!gameClosed&&
        restartTarget&&IsWindow(restartTarget)&&restartPid&&currentPid==restartPid&&captureRebuildCount_<3;''')
capture_change('source/main.cpp',
'''    if(closeRequested_) {DestroyWindow(control_);return;}
    if(gameClosed)RefreshTargets();''',
'''    if(closeRequested_) {DestroyWindow(control_);return;}
    if(retry) {
        ++captureRebuildCount_;
        // Child process is fully stopped, so all CUDA, NvOFA, NGX, and
        // swapchain resources will be created with fresh capture dimensions.
        if(StartEngineProcess(restartTarget,0)) {
            SetWindowTextW(status_,L"Capture size changed: rebuilding NvFBC and Latewarp automatically...");
            return;
        }
    }
    if(gameClosed)RefreshTargets();''')
capture_change('source/main.cpp',
'''    auto detail=ReadEngineError(engineStopEventName_);
    if(!detail.empty()) {''',
'''    if(dimensionsChanged) {
        SetWindowTextW(status_,L"Stopped: NvFBC capture dimensions remain unstable. Set the game resolution and press Start.");
        return;
    }
    if(!detail.empty()) {''')
capture_change('source/main.cpp',
'''        StartEngineProcess(target,static_cast<UINT>(selectedMultiplier));''',
'''        captureRebuildEpoch_=GetTickCount64();captureRebuildCount_=0;
        StartEngineProcess(target,static_cast<UINT>(selectedMultiplier));''')
capture_change('source/main.cpp',
'''                        throw std::runtime_error(std::string("NvFBC CUDA grab failed/recreate required: ")+std::string(nvfbcError.begin(),nvfbcError.end()));''',
'''                        if(gr==NvFbcGrabResult::Recreate&&nvfbcError.find(L"FG_CAPTURE_LAYOUT_CHANGED")!=std::wstring::npos)
                            throw std::runtime_error("FG_CAPTURE_LAYOUT_CHANGED: "+std::string(nvfbcError.begin(),nvfbcError.end()));
                        throw std::runtime_error(std::string("NvFBC CUDA grab failed/recreate required: ")+std::string(nvfbcError.begin(),nvfbcError.end()));''')
capture_change('source/main.cpp',
'''throw std::runtime_error("The game's capture resolution changed. Press Stop then Start to rebuild for the new 4:3/16:9 size.");''',
'''throw std::runtime_error("FG_CAPTURE_LAYOUT_CHANGED: Capture width, height or row pitch changed.");''')
# Always keep NvFBC's capture allocation at the driver's maximum footprint.
# If legacy direct OFA is enabled, the existing padded copy path is used.
capture_change('source/nvfbc_cuda_capture.cpp',
'''    paddedCapture_=!v102::CaptureFootprintCompatible(maxBufferBytes_,width_,height_,pitch)||pitch!=ofaPitch;''',
'''    paddedCapture_=true; // Maximum-sized RAW capture is safe across layout transitions.''')
capture_change('source/nvfbc_cuda_capture.cpp',
'''width_=fi.w;height_=fi.h;bufferWidth_=fi.bw;lastSourcePid_=fi.pid;
    if(directBytes_ && (width_!=directWidth_||height_!=directHeight_||bufferWidth_!=directBufferWidth_)) {
        e=L"V102 direct OFA capture dimensions changed. Restart capture.";return NvFbcGrabResult::Recreate;
    }''',
'''if(!fi.w||!fi.h||fi.bw<fi.w||UINT64(fi.bw)*fi.h*4ull>maxBufferBytes_) {
        e=L"NvFBC reported invalid live capture dimensions.";return NvFbcGrabResult::Fatal;
    }
    if(fi.w!=width_||fi.h!=height_||fi.bw!=bufferWidth_) {
        // No event/fence is published for a differently sized frame.
        if(!cuCtxSync_) {e=L"Cannot drain changed NvFBC capture layout.";return NvFbcGrabResult::Fatal;}
        const int sync=cuCtxSync_();
        if(sync){e=L"CUDA drain after capture layout change: "+CuResult(sync);return NvFbcGrabResult::Fatal;}
        e=L"FG_CAPTURE_LAYOUT_CHANGED: "+std::to_wstring(width_)+L"x"+std::to_wstring(height_)+L" pitch "+std::to_wstring(bufferWidth_)+L" -> "+std::to_wstring(fi.w)+L"x"+std::to_wstring(fi.h)+L" pitch "+std::to_wstring(fi.bw);
        return NvFbcGrabResult::Recreate;
    }
    lastSourcePid_=fi.pid;''')
print('Original NvFBC PID mode: changed-layout frames are drained and never published; parent recreates the engine up to three times per 30 seconds.')

# Dual target: capture selected DraFG HWND/PID and use a separately selected
# game HWND/PID for activation, focus gating and Raw Input. All changes live
# in FG; no hooks in DraFG or game and no capture-protection bypass.
def dual(a,b):
    capture_change('source/main.cpp',a,b)

dual('IDC_DYNAMIC_TARGET=108','IDC_DYNAMIC_TARGET=108, IDC_INPUT_TARGET=109')
dual('    HWND targetCombo_{};','    HWND targetCombo_{};\n    HWND inputCombo_{};\n    HWND inputTarget_{};\n    DWORD inputPid_{};')
dual('    bool TargetForeground() const;', '    bool TargetForeground() const;\n    bool InputWindowValid() const;')
dual('CW_USEDEFAULT, CW_USEDEFAULT, 600, 398,','CW_USEDEFAULT, CW_USEDEFAULT, 600, 468,')
dual('        engineMultiplierIndex_=multiplierIndex;',
'''        unsigned long long inputValue=0;
        unsigned inputProcess=0;
        if(!(args>>inputValue>>inputProcess)||!inputValue||!inputProcess)return 2;
        inputTarget_=reinterpret_cast<HWND>(static_cast<uintptr_t>(inputValue));
        inputPid_=static_cast<DWORD>(inputProcess);
        if(!InputWindowValid())return 4;
        engineMultiplierIndex_=multiplierIndex;''')
dual('    label(L"Window",18,17,80,22);','    label(L"Capture window (NvFBC PID)",18,17,420,22);')
dual('    label(L"Mode",18,90,150,22);',
'''    label(L"Input / focus window (optional)",18,90,542,22);
    inputCombo_=CreateWindowW(WC_COMBOBOXW,nullptr,
        WS_CHILD|WS_VISIBLE|CBS_DROPDOWNLIST|CBS_OWNERDRAWFIXED|CBS_HASSTRINGS|WS_VSCROLL,
        18,115,542,260,control_,reinterpret_cast<HMENU>(IDC_INPUT_TARGET),instance_,nullptr);
    SetWindowTheme(inputCombo_,L"DarkMode_Explorer",nullptr);
    label(L"Mode",18,160,150,22);''')
dual('18,115,200,220,control_,reinterpret_cast<HMENU>(IDC_MULTIPLIER)','18,185,200,220,control_,reinterpret_cast<HMENU>(IDC_MULTIPLIER)')
dual('label(L"Optical flow",240,90,320,22);','label(L"Optical flow",240,160,320,22);')
dual('197,115,155,32,control_,reinterpret_cast<HMENU>(IDC_DYNAMIC_TARGET)','197,185,155,32,control_,reinterpret_cast<HMENU>(IDC_DYNAMIC_TARGET)')
dual('240,121,320,24);','240,191,320,24);')
dual('18,163,263,34,control_','18,233,263,34,control_')
dual('297,163,263,34,control_','297,233,263,34,control_')
dual('label(L"Status / error",18,211,542,24);','label(L"Status / error",18,281,542,24);')
dual('18,239,542,98,control_','18,309,542,98,control_')
dual('''    if (!IsWindowVisible(hwnd) || hwnd == self->control_ || hwnd == self->presenter_) return TRUE;
    wchar_t title[512]{};
    GetWindowTextW(hwnd, title, 512);
    if (!title[0]) return TRUE;
    std::wstring text(title);
    DWORD pid{};
    GetWindowThreadProcessId(hwnd, &pid);''',
'''    if(hwnd==self->control_||hwnd==self->presenter_)return TRUE;
    DWORD pid{};GetWindowThreadProcessId(hwnd,&pid);
    if(!pid||pid==GetCurrentProcessId())return TRUE;
    wchar_t title[512]{};
    GetWindowTextW(hwnd,title,512);
    const bool visible=IsWindowVisible(hwnd)!=FALSE;
    bool dra=false;
    if(!visible||!title[0]){
        // Enumerate only DraFG's otherwise hidden/untitled top-level surfaces.
        // Query the public executable path, not its process memory.
        HANDLE process=OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,pid);
        if(process){
            wchar_t path[MAX_PATH]{};DWORD size=MAX_PATH;
            if(QueryFullProcessImageNameW(process,0,path,&size)){
                const auto name=std::filesystem::path(path).filename().wstring();
                dra=_wcsicmp(name.c_str(),L"drafg.exe")==0;
            }
            CloseHandle(process);
        }
        if(!dra)return TRUE;
        RECT r{};if(!GetWindowRect(hwnd,&r)||r.right-r.left<320||r.bottom-r.top<200)return TRUE;
    }
    std::wstring text(title);
    if(!title[0]){
        wchar_t cls[128]{};GetClassNameW(hwnd,cls,128);
        RECT r{};GetWindowRect(hwnd,&r);
        text=L"DraFG output ["+std::wstring(cls)+L"] "+std::to_wstring(r.right-r.left)+L"x"+std::to_wstring(r.bottom-r.top);
    }
    if(!visible)text+=L" (hidden)";''')
dual('''    SendMessageW(self->targetCombo_, CB_SETITEMDATA, index, reinterpret_cast<LPARAM>(hwnd));
    if (text.find''',
'''    if(index>=0)SendMessageW(self->targetCombo_,CB_SETITEMDATA,index,reinterpret_cast<LPARAM>(hwnd));
    if(visible&&title[0]){
        const auto inputIndex=SendMessageW(self->inputCombo_,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(entry));
        if(inputIndex>=0)SendMessageW(self->inputCombo_,CB_SETITEMDATA,inputIndex,reinterpret_cast<LPARAM>(hwnd));
    }
    if (text.find''')
dual('''    SendMessageW(targetCombo_, CB_RESETCONTENT, 0, 0);
    EnumWindows(EnumWindowsProc, reinterpret_cast<LPARAM>(this));''',
'''    const auto oldInputIndex=SendMessageW(inputCombo_,CB_GETCURSEL,0,0);
    const auto oldInput=oldInputIndex==CB_ERR?LPARAM(0):SendMessageW(inputCombo_,CB_GETITEMDATA,oldInputIndex,0);
    SendMessageW(targetCombo_, CB_RESETCONTENT, 0, 0);
    SendMessageW(inputCombo_,CB_RESETCONTENT,0,0);
    SendMessageW(inputCombo_,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(L"Same as capture window"));
    SendMessageW(inputCombo_,CB_SETITEMDATA,0,0);
    SendMessageW(inputCombo_,CB_SETCURSEL,0,0);
    EnumWindows(EnumWindowsProc, reinterpret_cast<LPARAM>(this));
    const auto inputCount=SendMessageW(inputCombo_,CB_GETCOUNT,0,0);
    for(LRESULT i=1;oldInput&&i<inputCount;++i)
        if(SendMessageW(inputCombo_,CB_GETITEMDATA,i,0)==oldInput){
            SendMessageW(inputCombo_,CB_SETCURSEL,i,0);break;
        }''')
dual('''bool App::TargetForeground() const {
    if (!target_ || !IsWindow(target_) || IsIconic(target_)) return false;
    HWND foreground=GetForegroundWindow();
    return foreground && (foreground==target_ || foreground==presenter_ ||
        GetAncestor(foreground,GA_ROOT)==target_);
}''',
'''bool App::InputWindowValid() const {
    if(!inputTarget_||!inputPid_||!IsWindow(inputTarget_))return false;
    DWORD pid=0;GetWindowThreadProcessId(inputTarget_,&pid);
    return pid==inputPid_;
}
bool App::TargetForeground() const {
    if(!target_||!IsWindow(target_)||IsIconic(target_)||!InputWindowValid()||IsIconic(inputTarget_))return false;
    if(inputTarget_!=target_&&!IsWindowVisible(target_))return false;
    const HWND foreground=GetForegroundWindow();
    return foreground&&(foreground==inputTarget_||GetAncestor(foreground,GA_ROOT)==inputTarget_||
        (inputTarget_==target_&&foreground==presenter_));
}''')
dual('''std::to_wstring(multiplierIndex)+L" "+std::to_wstring(dynamicTargetFps_)+L" 0 4 "+engineStopEventName_;''',
'''std::to_wstring(multiplierIndex)+L" "+std::to_wstring(dynamicTargetFps_)+L" 0 4 "+engineStopEventName_+
        L" "+std::to_wstring(static_cast<unsigned long long>(reinterpret_cast<uintptr_t>(inputTarget_)))+
        L" "+std::to_wstring(inputPid_);''')
dual('''    const LRESULT selectedMultiplier=0;''',
'''    if(!engineMode_){
        const auto index=SendMessageW(inputCombo_,CB_GETCURSEL,0,0);
        const auto data=index==CB_ERR?LPARAM(0):SendMessageW(inputCombo_,CB_GETITEMDATA,index,0);
        inputTarget_=data?reinterpret_cast<HWND>(data):target;
        inputPid_=0;
        if(IsWindow(inputTarget_))GetWindowThreadProcessId(inputTarget_,&inputPid_);
    }
    if(!InputWindowValid()){
        SetWindowTextW(status_,L"Select a running input / focus window.");return;
    }
    const LRESULT selectedMultiplier=0;''')
dual('''        StartEngineProcess(target,static_cast<UINT>(selectedMultiplier));
        return;''',
'''        if(StartEngineProcess(target,static_cast<UINT>(selectedMultiplier))&&inputTarget_!=target){
            // User explicitly selected this window and pressed Start.
            // Only activate the input window; never activate DraFG here.
            if(IsIconic(inputTarget_))ShowWindow(inputTarget_,SW_RESTORE);
            SetForegroundWindow(inputTarget_);
            SetWindowTextW(status_,L"Overlay mode: switch to the selected input window if needed. Waiting for DraFG output.");
        }
        return;''')
# Preserve the selected input HWND/PID during bounded automatic recovery.
dual('restartTarget&&IsWindow(restartTarget)&&restartPid&&currentPid==restartPid&&captureRebuildCount_<3;',
     'restartTarget&&IsWindow(restartTarget)&&restartPid&&currentPid==restartPid&&InputWindowValid()&&captureRebuildCount_<3;')
dual('mouseInputPump_.Start(targetPid_,presenter_)','mouseInputPump_.Start(inputPid_,presenter_)')
# Ordinary window mode retains its existing focus behavior.
dual('    if (IsIconic(target)) ShowWindow(target, SW_RESTORE); else ShowWindow(target, SW_SHOW);',
'''    if(inputTarget_==target){
        if(IsIconic(target))ShowWindow(target,SW_RESTORE);else ShowWindow(target,SW_SHOW);
    }''')
dual('    SetForegroundWindow(target);','    if(inputTarget_==target)SetForegroundWindow(target);')
dual('''        if(!nvfbcEarly.Init(selectedGamePid,nvfbcEarlyError))''','''        if(!nvfbcEarly.Init(selectedGamePid,nvfbcEarlyError))''') if False else None
dual('''        // Retry only transient CUDA creation failures, never alter capture permissions.''',
'''        if(inputTarget_!=target){
            // DraFG may hide its overlay until the game is foreground.
            // Let the user focus the game before probing the selected PID.
            PostStatus(L"Waiting for input focus and visible DraFG overlay...");
            const auto deadline=GetTickCount64()+20000ull;
            while(!TargetForeground()){
                if(stop_||!IsWindow(target)||!InputWindowValid())
                    throw std::runtime_error("Overlay startup cancelled or selected window closed.");
                if(GetTickCount64()>=deadline)
                    throw std::runtime_error("Overlay not visible with selected input window focused. Enable DraFG overlay and recordings, then retry.");
                Sleep(20);
            }
            // Allow the overlay to submit its first frames after focus.
            Sleep(200);
        }
        // Retry only transient CUDA creation failures, never alter capture permissions.''')
dual('''            HWND foreground=GetForegroundWindow();
            bool active=foregroundActive_.load(std::memory_order_acquire) &&
                (foreground==target||foreground==outputWindow||GetAncestor(foreground,GA_ROOT)==target);''',
'''            const bool active=foregroundActive_.load(std::memory_order_acquire)&&TargetForeground();''')
dual('''            HWND currentForeground=GetForegroundWindow();
            if(IsIconic(target)||(currentForeground!=target&&currentForeground!=outputWindow&&GetAncestor(currentForeground,GA_ROOT)!=target)) {''',
'''            if(!TargetForeground()) {''')
dual('''                if(!currentPid || currentPid!=targetPid_ || processExited) {''',
'''                if(!currentPid||currentPid!=targetPid_||processExited||!InputWindowValid()) {''')
dual('mi->CtlID==IDC_TARGET||mi->CtlID==IDC_MULTIPLIER','mi->CtlID==IDC_TARGET||mi->CtlID==IDC_INPUT_TARGET||mi->CtlID==IDC_MULTIPLIER')
dual('id==IDC_TARGET||id==IDC_MULTIPLIER','id==IDC_TARGET||id==IDC_INPUT_TARGET||id==IDC_MULTIPLIER')
dual('        case IDC_TARGET:\n            if(HIWORD(wp)==CBN_DROPDOWN','        case IDC_INPUT_TARGET:\n        case IDC_TARGET:\n            if(HIWORD(wp)==CBN_DROPDOWN')
# Apply to all matching parent/child enable transitions.
p=root/'source/main.cpp'
s=p.read_text(encoding='utf-8')
for state in ['TRUE','FALSE']:
    a='EnableWindow(GetDlgItem(control_, IDC_TARGET), '+state+');'
    assert s.count(a)>=1,(a,s.count(a))
    s=s.replace(a,a+'\n    EnableWindow(inputCombo_,'+state+');')
# Fullscreen hotkey must preserve the selected game's actual focus.
s=s.replace('SWP_FRAMECHANGED | SWP_SHOWWINDOW);','SWP_FRAMECHANGED | SWP_SHOWWINDOW | SWP_NOACTIVATE);')
p.write_bytes(s.encode('utf-8'))
print('Dual target NvFBC overlay mode: input HWND/PID carried across engine launch and layout recovery; capture PID preserved; nonactivating overlay and raw-input focus guard.')
