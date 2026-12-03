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


# Matched Frame Warp refinement: exact flow lifetime, estimated source camera
# history, and automatic real-image motion mask. No fabricated camera matrices.
p=root/"source/pre_fg_warp.h"
s=p.read_text(encoding="utf-8")
sub("    void Shutdown();","    void Shutdown();\n    void ResetHistory();")
sub("        ID3D12Resource* output{};", "        ID3D12Resource* noWarpMask{};\n        bool absolutePose{};\n        float sourceYaw{},sourcePitch{},previousYaw{},previousPitch{};\n        ID3D12Resource* output{};")
p.write_bytes(s.encode("utf-8"))
p=root/"source/pre_fg_warp.cpp"
s=p.read_text(encoding="utf-8")
sub("void PreFgWarp::Shutdown() {",'''void PreFgWarp::ResetHistory(){
    if(feature_){Check(NVSDK_NGX_D3D12_ReleaseFeature(feature_),L"NGX reset stale history");feature_=nullptr;}
    allocatedWidth_=allocatedHeight_=frameId_=0;evaluated_=false;
}
void PreFgWarp::Shutdown() {''')
sub('parameters_->Set("Latewarp.NoWarpMask",static_cast<ID3D12Resource*>(nullptr));','parameters_->Set("Latewarp.NoWarpMask",f.noWarpMask);')
sub('    auto& source=sourceCamera_;','''    auto source=f.absolutePose?Camera(f.sourceYaw,f.sourcePitch):sourceCamera_;
    auto previous=f.absolutePose?Camera(f.previousYaw,f.previousPitch):source;''')
sub('parameters_->Set("Latewarp.PrevRenderedWorldToViewMatrix",static_cast<void*>(source.data()));','parameters_->Set("Latewarp.PrevRenderedWorldToViewMatrix",static_cast<void*>(previous.data()));')
sub('    auto target=(yaw==0.0f && pitch==0.0f)?sourceCamera_:Camera(yaw,pitch);','''    auto target=f.absolutePose?Camera(std::remainder(f.sourceYaw+yaw,6.28318530718f),
        std::clamp(f.sourcePitch+pitch,-1.553343f,1.553343f)):
        ((yaw==0.0f && pitch==0.0f)?sourceCamera_:Camera(yaw,pitch));''')
p.write_bytes(s.encode("utf-8"))
p=root/"source/v130_protected_warp.h"
s=p.read_text(encoding="utf-8")
a=s.index("float4 PSMask(V v):SV_Target{")
b=s.index("float maskAt(",a)
s=s[:a]+'''// Evidence-based temporal foreground detection. No full top/bottom bands.
float patchCost(float2 u,float2 shift){
    float total=0;
    const float2 taps[5]={float2(0,0),float2(2,0),float2(-2,0),float2(0,2),float2(0,-2)};
    [unroll]for(int k=0;k<5;++k){
        float2 a=u+taps[k]*pixel;
        total+=diff(realNow.SampleLevel(bilinear,a,0).rgb,realOld.SampleLevel(bilinear,a+shift,0).rgb);
    }
    return total*.2;
}
float4 PSMask(V v):SV_Target{
    float2 u=v.uv,q=project(u,history);
    float guard=centerGuard(u);
    if(historyValid<.5||!inside(q))return float4(guard,0,0,1);
    float travel=length((q-u)/pixel);
    float old=protectOld.SampleLevel(bilinear,u,0).r;
    if(travel<.65)return float4(max(guard,old*.98),0,0,1);
    float world=patchCost(u,q-u);
    if(world<.020)return float4(guard,0,0,1);
    float2 offset=0;float best=patchCost(u,offset);
    if(best>.024){
        const float2 axes[4]={float2(1,0),float2(-1,0),float2(0,1),float2(0,-1)};
        [unroll]for(int level=0;level<2;++level){
            float2 origin=offset;
            [unroll]for(int k=0;k<4;++k){
                float2 candidate=origin+axes[k]*pixel*(level==0?4:1);
                if(inside(u+candidate)){
                    float cost=patchCost(u,candidate);
                    if(cost<best){best=cost;offset=candidate;}
                }
            }
        }
    }
    float separation=length((q-u-offset)/pixel);
    float evidence=smoothstep(.014,.075,world-best)*(1-smoothstep(.025,.105,best));
    float2 cameraPixels=(q-u)/pixel;
    float follows=saturate(dot(offset/pixel,cameraPixels)/max(dot(cameraPixels,cameraPixels),1e-4));
    float weight=(1-follows)*evidence*smoothstep(.65,2.5,separation);
    return float4(max(guard,weight),0,0,1);
}
'''+s[b:]
sub('Params p,ID3D12Resource* generatedSource){','Params p,ID3D12Resource* generatedSource,bool maskOnly=false){')
sub('        Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);draw(warp_.Get(),(cacheIsReal_?4:0)+index_,target);Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);','''        if(!maskOnly){Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
            draw(warp_.Get(),(cacheIsReal_?4:0)+index_,target);Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);}''')
sub('for(auto& rt:p.BlendState.RenderTarget)rt.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;','''for(auto& rt:p.BlendState.RenderTarget){rt.SrcBlend=D3D12_BLEND_ONE;rt.DestBlend=D3D12_BLEND_ZERO;rt.BlendOp=D3D12_BLEND_OP_ADD;
            rt.SrcBlendAlpha=D3D12_BLEND_ONE;rt.DestBlendAlpha=D3D12_BLEND_ZERO;rt.BlendOpAlpha=D3D12_BLEND_OP_ADD;
            rt.LogicOp=D3D12_LOGIC_OP_NOOP;rt.RenderTargetWriteMask=D3D12_COLOR_WRITE_ENABLE_ALL;}''')
sub('p.DepthStencilState.DepthEnable=FALSE;p.DepthStencilState.StencilEnable=FALSE;','''p.DepthStencilState.DepthEnable=FALSE;p.DepthStencilState.DepthWriteMask=D3D12_DEPTH_WRITE_MASK_ZERO;
            p.DepthStencilState.DepthFunc=D3D12_COMPARISON_FUNC_ALWAYS;p.DepthStencilState.StencilEnable=FALSE;
            p.DepthStencilState.FrontFace={D3D12_STENCIL_OP_KEEP,D3D12_STENCIL_OP_KEEP,D3D12_STENCIL_OP_KEEP,D3D12_COMPARISON_FUNC_ALWAYS};
            p.DepthStencilState.BackFace=p.DepthStencilState.FrontFace;''')
p.write_bytes(s.encode("utf-8"))
p=root/"source/main.cpp"
s=p.read_text(encoding="utf-8")
sub('if(v130WarpEnabled_)d.v130Warp.Init(d.device.Get(),d.backBuffers[0].Get(),v132Native_);','if(matchedWarp_||v130WarpEnabled_)d.v130Warp.Init(d.device.Get(),d.backBuffers[0].Get(),matchedWarp_||v132Native_);')
sub('if(v130WarpEnabled_){d.v130Warp.ResetHistory();','if(matchedWarp_||v130WarpEnabled_){d.v130Warp.ResetHistory();')
sub('if(v130WarpEnabled_ && !d.v130Warp.Available','if((matchedWarp_||v130WarpEnabled_) && !d.v130Warp.Available')
sub('                        d.v120HistoryQueue->ExecuteCommandLists(1,motion);','''                        // Native NGX also reads this exact packed flow. Its
                        // consumption cannot end until both queues have read it.
                        if(matchedWarp_ && lastGpuDone && d.frameFence->GetCompletedValue()<lastGpuDone)
                            HR(d.v120HistoryQueue->Wait(d.frameFence.Get(),lastGpuDone),"Matched warp flow reader");
                        d.v120HistoryQueue->ExecuteCommandLists(1,motion);''')
sub('                if(matchedWarp_ && real && previousTime>0 && jobState.load(std::memory_order_acquire)!=0 &&','''                if(matchedWarp_ && real){
                    V130ProtectedWarp::Params mp{};
                    if(previousTime>0 && timestamp>previousTime && timestamp-previousTime<=freq/10){
                        const auto m=v130CameraBetween(previousTime,timestamp);
                        mp.historyX=std::clamp(m.first,-.22f,.22f);mp.historyY=std::clamp(m.second,-.22f,.22f);mp.historyValid=1;
                    }
                    mp.tanX=v130TanX;mp.tanY=v130TanY;mp.invW=1.f/d.width;mp.invH=1.f/d.height;
                    mp.keyR=gCrosshairKeyRed;mp.keyG=gCrosshairKeyGreen;mp.keyB=gCrosshairKeyBlue;mp.keyThreshold=gCrosshairColorThreshold;
                    const UINT64 maskDone=d.nextAllocatorFenceValue++;
                    d.v130Warp.Submit(d.queue.Get(),d.frameFence.Get(),maskDone,d.backBuffers[frame].Get(),d.cachedBackbufferRtvs[frame],true,true,mp,nullptr,true);
                    lastGpuDone=maskDone;
                }
                if(matchedWarp_ && real && previousTime>0 && jobState.load(std::memory_order_acquire)!=0 &&''')
sub('                                const UINT64 warpDone=d.nextAllocatorFenceValue++;\n                                d.matchedWarp.Submit', '''                                const auto prevPoseTime=std::max<LONGLONG>(1,previousTime-LONGLONG(gV131PoseAgeMs*double(freq)/1000.0));
                                const auto stepPose=v130CameraBetween(prevPoseTime,poseTime);
                                const UINT64 warpDone=d.nextAllocatorFenceValue++;
                                d.matchedWarp.Submit''')
sub('gCameraVerticalFovDegrees,gCameraHorizontalFovDegrees,gDLSS.CompactActiveFlowSlot());','''gCameraVerticalFovDegrees,gCameraHorizontalFovDegrees,gDLSS.CompactActiveFlowSlot(),
                                    d.v130Warp.NativeMask(),timestamp,previousTime,-stepPose.first,-stepPose.second);''')
p.write_bytes(s.encode("utf-8"))
with (root/"START-HERE.txt").open("a",encoding="utf-8") as f:
    f.write("\nRefinement: automatic temporal mask submitted to NGX (heuristic, not learned segmentation). The source and previous rendered rotations follow calibrated observed mouse counts; native history resets after a skipped pair. Translation and auto-FOV models are not integrated. Exact flow remains protected until both consumers finish.\n")
print("Matched warp pose history, temporal mask and cross-queue flow lifetime patched")
