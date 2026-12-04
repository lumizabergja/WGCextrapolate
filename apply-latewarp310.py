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
