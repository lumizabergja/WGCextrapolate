from pathlib import Path
root=Path("fg")
main=root/"source/main.cpp"
s=main.read_text(encoding="utf-8-sig")
def change(a,b,count=1):
    global s
    n=s.count(a)
    if n<count:
        raise RuntimeError(f"Unexpected UltraLite baseline: {a[:100]} ({n})")
    s=s.replace(a,b,count)
change('#include "pre_fg_warp.h"', '#include "pre_fg_warp.h"\n#include "ultra_native_framewarp.h"')
change("IDC_DYNAMIC_TARGET=108","IDC_DYNAMIC_TARGET=108, IDC_NATIVE_FRAMEWARP=109")
change("static constexpr bool frameWarpEnabled_=false;","bool nativeWarp_=false;\n    static constexpr bool frameWarpEnabled_=false;")
# Add resource lifetime to worker-owned DX12 state; no allocation if unchecked.
change("    PreFgWarp latewarp;", "    PreFgWarp latewarp;\n    UltraNativeFrameWarp experimentalWarp;")
change("|| warp!=0 || grid!=4)", "|| warp>1 || grid!=4)")
change("engineDynamicTarget_=dynamicTarget;", "engineDynamicTarget_=dynamicTarget;\n        nativeWarp_=warp!=0;")
change("600, 398, nullptr", "600, 431, nullptr")
change('    CreateWindowW(L"BUTTON",L"Start",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,', '''    HWND fw=CreateWindowW(L"BUTTON",L"Reflex 2 / Native Frame Warp (experimental)",WS_CHILD|WS_VISIBLE|BS_AUTOCHECKBOX,
        18,154,542,29,control_,reinterpret_cast<HMENU>(IDC_NATIVE_FRAMEWARP),instance_,nullptr);
    SendMessageW(fw,BM_SETCHECK,nativeWarp_?BST_CHECKED:BST_UNCHECKED,0);
    CreateWindowW(L"BUTTON",L"Start",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,''')
change("18,163,263,34","18,196,263,34")
change("297,163,263,34","297,196,263,34")
change('label(L"Status / error",18,211,542,24);','label(L"Status / error",18,244,542,24);')
change("18,239,542,98","18,272,542,98")
change('std::to_wstring(dynamicTargetFps_)+L" 0 4 "+engineStopEventName_', 'std::to_wstring(dynamicTargetFps_)+L" "+std::to_wstring(nativeWarp_?1u:0u)+L" 4 "+engineStopEventName_')
change("    nvofGrid_=4; // Turing: 4x4 FAST only.", '''    nativeWarp_=SendDlgItemMessageW(control_,IDC_NATIVE_FRAMEWARP,BM_GETCHECK,0,0)==BST_CHECKED;
    if(nativeWarp_ && multiplier_==1) {
        SetWindowTextW(status_,L"Experimental native Frame Warp requires 2x-6x or Dynamic. Off remains the original native-only path.");
        return;
    }
    if(nativeWarp_) {
        wchar_t exe[MAX_PATH]{};
        if(!GetModuleFileNameW(nullptr,exe,MAX_PATH) || !std::filesystem::is_regular_file(std::filesystem::path(exe).parent_path()/L"nvngx_latewarp.dll")) {
            SetWindowTextW(status_,L"Native Frame Warp unavailable: put nvngx_latewarp.dll beside FG.exe.");
            return;
        }
    }
    nvofGrid_=4; // Turing: 4x4 FAST only.''')
# Disable/re-enable the toggle together with Start to avoid live changes.
s=s.replace("EnableWindow(GetDlgItem(control_, IDC_START), FALSE);","EnableWindow(GetDlgItem(control_, IDC_START), FALSE);\n    EnableWindow(GetDlgItem(control_, IDC_NATIVE_FRAMEWARP), FALSE);")
s=s.replace("EnableWindow(GetDlgItem(control_, IDC_START), TRUE);","EnableWindow(GetDlgItem(control_, IDC_START), TRUE);\n    EnableWindow(GetDlgItem(control_, IDC_NATIVE_FRAMEWARP), TRUE);")
change("reflexTiming_ = gPresenterReflex?1u:0u;","reflexTiming_ = (gPresenterReflex||nativeWarp_)?1u:0u;")
change("if(v130WarpEnabled_ || (frameWarpEnabled_ && gDedicatedMouseThread) || v118Mouse)","if(nativeWarp_ || v130WarpEnabled_ || (frameWarpEnabled_ && gDedicatedMouseThread) || v118Mouse)")
change("desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;","desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;\n        if(nativeWarp_)desc.BufferUsage|=DXGI_USAGE_SHADER_INPUT;")
change("            if(v130WarpEnabled_)d.v130Warp.Init",'''            if(nativeWarp_) {
                wchar_t exe[MAX_PATH]{};
                if(!GetModuleFileNameW(nullptr,exe,MAX_PATH))throw std::runtime_error("Native Frame Warp: executable path unavailable");
                d.experimentalWarp.Init(d.device.Get(),d.queue.Get(),d.width,d.height,std::filesystem::path(exe).parent_path());
            }
            if(v130WarpEnabled_)d.v130Warp.Init''')
change("                // V128: final latest-frame arbitration, even if NvOFA has already started.",'''                if(nativeWarp_) {
                    const auto pending=d.experimentalWarp.Pending(d.swapchain->GetCurrentBackBufferIndex(),d.frameFence->GetCompletedValue());
                    if(pending){waitProgress(nullptr,d.frameFence.Get(),pending,1);continue;}
                }
                // V128: final latest-frame arbitration, even if NvOFA has already started.''')
change("                // Anchor pacing to the actual Present call, not its potentially delayed return.",'''                // NGX registration/late camera evaluation occurs only on a captured real
                // frame. Never feed a generated frame into the native feature's history.
                if(nativeWarp_ && real) {
                    const auto poseTime=std::max<LONGLONG>(1,timestamp-LONGLONG(gV131PoseAgeMs*double(freq)/1000.0));
                    const UINT64 warpDone=d.nextAllocatorFenceValue++;
                    d.experimentalWarp.Submit(d.queue.Get(),d.frameFence.Get(),warpDone,frame,d.backBuffers[frame].Get(),
                        d.cachedBackbufferRtvs[frame],poseTime,&SampleUltraNativeCamera,v130Aspect,
                        gCameraVerticalFovDegrees,gCameraHorizontalFovDegrees);
                    lastGpuDone=warpDone;
                }
                // Anchor pacing to the actual Present call, not its potentially delayed return.''')
change("struct CaptureState {",'''// A rotation-only safety clamp limits extrapolation at large mouse turns.
std::pair<float,float> SampleUltraNativeCamera(LONGLONG ticks) {
    auto p=SampleLateMouseCamera(ticks);
    return {std::clamp(p.first,-0.12f,0.12f),std::clamp(p.second,-0.12f,0.12f)};
}
struct CaptureState {''')
change("    d.motionAlign.Shutdown();\n    d.latewarp.Shutdown();","    d.experimentalWarp.Shutdown();\n    d.motionAlign.Shutdown();\n    d.latewarp.Shutdown();")
main.write_text(s,encoding="utf-8")
(root/"source/ultra_native_framewarp.h").write_text(Path("ultra_native_framewarp.h").read_text(encoding="utf-8"),encoding="utf-8")
(root/"REFLEX2-EXPERIMENTAL.txt").write_text(Path("REFLEX2-EXPERIMENTAL.txt").read_text(encoding="utf-8"),encoding="utf-8")
# Preserve old build output name for CI; add instructions to the source archive.
print("UltraLite native NGX final-present experiment applied. Frame Warp default OFF.")


# NGX discovery is optional when the runtime does not implement the query.
# Do not override a reported unsupported feature or denial.
warp=root/"source/pre_fg_warp.cpp"
w=warp.read_text(encoding="utf-8-sig")
def replace_warp(before,after):
    global w
    if w.count(before)!=1:
        raise RuntimeError("Unexpected NGX wrapper baseline: "+before[:90])
    w=w.replace(before,after,1)
replace_warp(
'''    Check(NVSDK_NGX_D3D12_GetFeatureRequirements(adapter.Get(),&discovery,&requirement),L"NGX Frame Warp support");
    if (requirement.FeatureSupported!=0) throw std::runtime_error("NVIDIA Frame Warp unsupported by GPU/driver");''',
'''    DXGI_ADAPTER_DESC1 adapterDesc{};
    if (FAILED(adapter->GetDesc1(&adapterDesc)) || adapterDesc.VendorId!=0x10DE ||
        (adapterDesc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE))
        throw std::runtime_error("Native Frame Warp requires the actual NVIDIA hardware adapter");
    const auto supportResult=NVSDK_NGX_D3D12_GetFeatureRequirements(adapter.Get(),&discovery,&requirement);
    // The output is only valid on success (NVIDIA NGX API contract).
    // NotImplemented means discovery is unavailable, not that support was granted.
    // In that single case, the normal native CreateFeature call is authoritative.
    if (NVSDK_NGX_SUCCEED(supportResult)) {
        if (requirement.FeatureSupported!=0)
            throw std::runtime_error("NGX Frame Warp unsupported: support mask "+std::to_string(static_cast<unsigned>(requirement.FeatureSupported)));
    } else if (static_cast<unsigned>(supportResult)!=0xBAD00012u) {
        Check(supportResult,L"NGX Frame Warp support");
    }''')
replace_warp(
'''    status_=L"NVIDIA Latewarp initialized; awaiting real frames";''',
'''    status_=static_cast<unsigned>(supportResult)==0xBAD00012u
        ? L"NGX discovery unavailable (NotImplemented); awaiting native creation"
        : L"NVIDIA Latewarp initialized; awaiting real frames";''')
replace_warp(
'''        Check(NVSDK_NGX_D3D12_CreateFeature(list,NVSDK_NGX_Feature_Reserved15,parameters_,&feature_),L"NGX create Latewarp");''',
'''        const auto createResult=NVSDK_NGX_D3D12_CreateFeature(list,NVSDK_NGX_Feature_Reserved15,parameters_,&feature_);
        Check(createResult,L"NGX native Frame Warp creation");
        if(!feature_) throw std::runtime_error("NGX native Frame Warp creation returned no feature handle");''')
warp.write_text(w,encoding="utf-8")
print("Ada compatibility: unimplemented discovery is inconclusive; actual native creation/evaluation must succeed.")
