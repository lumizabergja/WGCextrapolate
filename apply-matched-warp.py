from pathlib import Path
import sys,shutil
sys.stderr=sys.stdout
root=Path("fg")
p=root/"source/main.cpp"
s=p.read_text(encoding="utf-8")
def sub(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
sub('#include "pre_fg_warp.h"','#include "pre_fg_warp.h"\n#include "matched_real_framewarp.h"')
sub('IDC_DYNAMIC_TARGET=108','IDC_DYNAMIC_TARGET=108, IDC_MATCHED_WARP=109')
sub('static constexpr bool frameWarpEnabled_=false;','bool matchedWarp_=false;\n    static constexpr bool frameWarpEnabled_=false;')
sub('    PreFgWarp latewarp;','    PreFgWarp latewarp;\n    MatchedRealFrameWarp matchedWarp;')
sub('|| warp!=0 || grid!=4)','|| warp>1 || grid!=4)')
sub('engineDynamicTarget_=dynamicTarget;','engineDynamicTarget_=dynamicTarget;\n        matchedWarp_=warp!=0;')
sub('600, 398, nullptr','600, 431, nullptr')
sub('    CreateWindowW(L"BUTTON",L"Start",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,','''    HWND fw=CreateWindowW(L"BUTTON",L"Reflex 2 / Frame Warp (experimental, slower)",WS_CHILD|WS_VISIBLE|BS_AUTOCHECKBOX,
        18,154,542,29,control_,reinterpret_cast<HMENU>(IDC_MATCHED_WARP),instance_,nullptr);
    SendMessageW(fw,BM_SETCHECK,matchedWarp_?BST_CHECKED:BST_UNCHECKED,0);
    CreateWindowW(L"BUTTON",L"Start",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,''')
sub('18,163,263,34','18,196,263,34')
sub('297,163,263,34','297,196,263,34')
sub('label(L"Status / error",18,211,542,24);','label(L"Status / error",18,244,542,24);')
sub('18,239,542,98','18,272,542,98')
sub('std::to_wstring(dynamicTargetFps_)+L" 0 4 "+engineStopEventName_','std::to_wstring(dynamicTargetFps_)+L" "+std::to_wstring(matchedWarp_?1u:0u)+L" 4 "+engineStopEventName_')
sub('    nvofGrid_=4; // Turing: 4x4 FAST only.','''    matchedWarp_=SendDlgItemMessageW(control_,IDC_MATCHED_WARP,BM_GETCHECK,0,0)==BST_CHECKED;
    if(matchedWarp_ && multiplier_==1){
        SetWindowTextW(status_,L"Experimental Frame Warp requires 2x-6x or Dynamic.");return;
    }
    if(matchedWarp_){
        wchar_t exe[32768]{};
        if(!GetModuleFileNameW(nullptr,exe,32768) || !std::filesystem::is_regular_file(std::filesystem::path(exe).parent_path()/L"nvngx_latewarp.dll")){
            SetWindowTextW(status_,L"Frame Warp requires nvngx_latewarp.dll beside FG.exe.");return;
        }
    }
    nvofGrid_=4; // Turing: 4x4 FAST only.''')
s=s.replace('EnableWindow(GetDlgItem(control_, IDC_START), FALSE);','EnableWindow(GetDlgItem(control_, IDC_START), FALSE);\n    EnableWindow(GetDlgItem(control_, IDC_MATCHED_WARP), FALSE);')
s=s.replace('EnableWindow(GetDlgItem(control_, IDC_START), TRUE);','EnableWindow(GetDlgItem(control_, IDC_START), TRUE);\n    EnableWindow(GetDlgItem(control_, IDC_MATCHED_WARP), TRUE);')
sub('reflexTiming_ = gPresenterReflex?1u:0u;','reflexTiming_ = (gPresenterReflex||matchedWarp_)?1u:0u;')
sub('if(v130WarpEnabled_ || (frameWarpEnabled_ && gDedicatedMouseThread) || v118Mouse)','if(matchedWarp_ || v130WarpEnabled_ || (frameWarpEnabled_ && gDedicatedMouseThread) || v118Mouse)')
sub('desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;','desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;\n        if(matchedWarp_)desc.BufferUsage|=DXGI_USAGE_SHADER_INPUT;')
sub('            if(v130WarpEnabled_)d.v130Warp.Init','''            if(matchedWarp_) {
                wchar_t exe[32768]{};
                if(!GetModuleFileNameW(nullptr,exe,32768))throw std::runtime_error("Frame Warp: executable path unavailable");
                if(d.width!=d.sourceWidth||d.height!=d.sourceHeight)throw std::runtime_error("Frame Warp requires native capture extent");
                ID3D12Resource* slots[NvofBridge::kFlowSlots]{};
                for(UINT i=0;i<NvofBridge::kFlowSlots;++i)slots[i]=gDLSS.CompactFlowResource(i);
                d.matchedWarp.Init(d.device.Get(),d.queue.Get(),d.width,d.height,std::filesystem::path(exe).parent_path(),
                    gDLSS.CompactFlowWidth(),gDLSS.CompactFlowHeight(),slots,NvofBridge::kFlowSlots);
            }
            if(v130WarpEnabled_)d.v130Warp.Init''')
sub('                // Anchor pacing to the actual Present call, not its potentially delayed return.','''                // Optional quality-first matched-geometry mode. This is intentionally
                // separate from the nonblocking real-frame path when unchecked.
                // Never feed a generated frame into native NGX history.
                if(matchedWarp_ && real && previousTime>0 && jobState.load(std::memory_order_acquire)!=0 &&
                   job.sequence==sequence && d.matchedWarp.Capture(d.queue.Get(),d.frameFence.Get(),d.backBuffers[frame].Get(),timestamp)) {
                    LARGE_INTEGER started{};QueryPerformanceCounter(&started);
                    bool depthReady=false;
                    while(!stop_ && !paused_) {
                        LARGE_INTEGER check{};QueryPerformanceCounter(&check);
                        if(check.QuadPart-started.QuadPart>freq/4)break;
                        if(!depthReady)depthReady=d.matchedWarp.Stage(timestamp);
                        if(jobState.load(std::memory_order_acquire)==2) {
                            if(jobError)std::rethrow_exception(jobError);
                            if(!jobFlow)break;
                            if(depthReady && !gDLSS.MotionWouldBlockNow() && gDLSS.HasHardwareMotion()){
                                const auto poseTime=std::max<LONGLONG>(1,timestamp-LONGLONG(gV131PoseAgeMs*double(freq)/1000.0));
                                const UINT64 warpDone=d.nextAllocatorFenceValue++;
                                d.matchedWarp.Submit(d.queue.Get(),d.frameFence.Get(),warpDone,frame,d.backBuffers[frame].Get(),
                                    d.cachedBackbufferRtvs[frame],poseTime,&SampleMatchedCamera,v130Aspect,
                                    gCameraVerticalFovDegrees,gCameraHorizontalFovDegrees,gDLSS.CompactActiveFlowSlot());
                                lastGpuDone=warpDone;
                                break;
                            }
                        }
                        Sleep(1);
                    }
                }
                // Anchor pacing to the actual Present call, not its potentially delayed return.''')
sub('struct CaptureState {','''std::pair<float,float> SampleMatchedCamera(LONGLONG stamp){
    const auto p=SampleLateMouseCamera(stamp);
    return {std::clamp(p.first,-.12f,.12f),std::clamp(p.second,-.12f,.12f)};
}
struct CaptureState {''')
sub('    d.motionAlign.Shutdown();\n    d.latewarp.Shutdown();','    d.matchedWarp.Shutdown();\n    d.motionAlign.Shutdown();\n    d.latewarp.Shutdown();')
p.write_bytes(s.encode("utf-8"))
shutil.copyfile("matched_real_framewarp.h",root/"source/matched_real_framewarp.h")
p=root/"tests/extract_shaders.py"
with p.open("a",encoding="utf-8") as f:
    f.write('\ns=(root/"source/matched_real_framewarp.h").read_text(encoding="utf-8")\n(out/"matched_warp.hlsl").write_text(s.split(\'R"SHADER(\',1)[1].split(\')SHADER"\',1)[0])\n(out/"matched_motion.hlsl").write_text(s.split(\'R"FLOW(\',1)[1].split(\')FLOW"\',1)[0])\n')
p=root/"tests/compile_shaders.cpp"
s=p.read_text(encoding="utf-8")
sub('int main() {','''int main() {
    for(const char* entry : {"VS","PS","CS"}) {
        Microsoft::WRL::ComPtr<ID3DBlob> code,errors;
        HRESULT hr=D3DCompileFromFile(entry[0]=='C'?L"shader-check/matched_motion.hlsl":L"shader-check/matched_warp.hlsl",
            nullptr,nullptr,entry,entry[0]=='V'?"vs_5_0":entry[0]=='C'?"cs_5_0":"ps_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(errors)std::fwrite(errors->GetBufferPointer(),1,errors->GetBufferSize(),stderr);
        if(FAILED(hr))return 1;
        std::printf("Compiled matched real warp %s\\n",entry);
    }''')
p.write_bytes(s.encode("utf-8"))
with (root/"START-HERE.txt").open("a",encoding="utf-8") as f:
    f.write("\nOptional checkbox: Reflex 2 / Frame Warp (experimental, slower). Requires supplied NVIDIA runtime, native capture extent, 2x-6x or Dynamic. Uses exact current real-frame AI depth and NvOFA motion; camera projection configured in INI, latest observed mouse rotation. First frame, missed flow, or 250ms geometry timeout: untouched real frame, never fabricated flat depth. Generated frames use existing FG unchanged. No engine HUD-less layer, no visual pose network or translation. Native NGX evaluation is pre-present, not equivalent to engine-native Reflex 2. Test only offline. Unvalidated GPU latency and compatibility.\n")
print("Matched real-frame native NGX integration applied")
