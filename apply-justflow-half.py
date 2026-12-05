from pathlib import Path
import re
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1, "anchor mismatch: "+a[:100]
    return s.replace(a,b,1)
def edit(name, fn):
    p=root/name
    p.write_text(fn(p.read_text(encoding="utf-8")),encoding="utf-8")

# JustFlow Warp algorithm, adapted from wealdly/JustFlow (MIT).
# Use existing native-resolution real history SRVs; 2x2 bilinear samples are
# equivalent to box-filtered luma at half-resolution texel centers.
shader=r"""
// Adapted from JustFlow shaders/warp.hlsl (c) 2026 wealdly, MIT.
Texture2D<float4> currentFrame:register(t0);
Texture2D<float2> backwardFlow:register(t1);
Texture2D<float4> previousFrame:register(t2);
SamplerState samp:register(s0);
cbuffer Settings:register(b0){float horizon;float2 motionInv;float maxMotion;float top;float bottom;float centerRadius;float aspect;float priorScale;float2 gridExtent;float fastMode;};
struct V {float4 p:SV_Position;float2 uv:TEXCOORD0;};
V VS(uint id:SV_VertexID){
 V o; float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
 o.p=float4(p,0,1);o.uv=float2((p.x+1)*0.5,1-(p.y+1)*0.5);return o;
}
float gray(float3 c){return dot(c,float3(.299,.587,.114));}
float StaticWeight(float2 uv,float2 duv){
 const float2 cross[5]={float2(0,0),float2(-1,0),float2(1,0),float2(0,-1),float2(0,1)};
 float e0=0,ef=0;
 [unroll] for(int i=0;i<5;++i){
  float2 p=uv+cross[i]*motionInv;
  float c=gray(currentFrame.SampleLevel(samp,p,0).rgb);
  e0+=abs(gray(previousFrame.SampleLevel(samp,p,0).rgb)-c);
  ef+=abs(gray(previousFrame.SampleLevel(samp,p+duv,0).rgb)-c);
 }
 return saturate((.6*ef-e0)/(.4*ef+1e-3));
}
float4 PS(V i):SV_Target{
 float2 uv=i.uv;
 float4 base=currentFrame.SampleLevel(samp,uv,0);
 float2 center=(uv-.5)*float2(aspect,1);
 [branch] if(horizon<=.00001 || uv.y<=top || uv.y>=1-bottom || dot(center,center)<=centerRadius*centerRadius)return base;
 float2 duv=backwardFlow.SampleLevel(samp,uv,0)*motionInv;
 float4 c=currentFrame.SampleLevel(samp,saturate(uv+duv*horizon),0);
 float ws=StaticWeight(uv,duv);
 [branch] if(ws>.001)c=lerp(c,base,ws);
 return float4(c.rgb,1);
}
"""
def hlsl(s):
    m=re.search(r'(static constexpr char shader\[\]=R"HLSL\()(.*?)(\)HLSL";)',s,re.S)
    assert m
    s=s[:m.start(2)]+"\n"+shader+s[m.end(2):]
    return sub(s,"horizon,1.0f/w_,1.0f/h_,","horizon,1.0f/std::max(1u,w_/2),1.0f/std::max(1u,h_/2),")
edit("v117_extrapolation.h",hlsl)

# Driver JIT CUDA kernel: four native pixels -> one ABGR8 input pixel.
# GPU device-to-device, existing RAW cache fences protect its input/output.
ptx=r'''
.version 6.4
.target sm_52
.address_size 64
.visible .entry HalfABGR(
 .param .u64 src, .param .u64 dst, .param .u32 sp,
 .param .u32 dp, .param .u32 w, .param .u32 h)
{
 .reg .pred %p<4>;
 .reg .b32 %r<32>;
 .reg .b64 %rd<12>;
 ld.param.u64 %rd0,[src];
 ld.param.u64 %rd1,[dst];
 ld.param.u32 %r0,[sp];
 ld.param.u32 %r1,[dp];
 ld.param.u32 %r2,[w];
 ld.param.u32 %r3,[h];
 mov.u32 %r4,%ctaid.x;
 mov.u32 %r5,%ntid.x;
 mov.u32 %r6,%tid.x;
 mad.lo.u32 %r7,%r4,%r5,%r6;
 mov.u32 %r4,%ctaid.y;
 mov.u32 %r5,%ntid.y;
 mov.u32 %r6,%tid.y;
 mad.lo.u32 %r8,%r4,%r5,%r6;
 setp.ge.u32 %p0,%r7,%r2;
 setp.ge.u32 %p1,%r8,%r3;
 or.pred %p2,%p0,%p1;
 @%p2 bra DONE;
 shl.b32 %r9,%r7,3;
 shl.b32 %r10,%r8,1;
 mul.wide.u32 %rd2,%r10,%r0;
 cvt.u64.u32 %rd3,%r9;
 add.u64 %rd4,%rd0,%rd2;
 add.u64 %rd4,%rd4,%rd3;
 cvt.u64.u32 %rd5,%r0;
 add.u64 %rd5,%rd4,%rd5;
 ld.global.u32 %r11,[%rd4];
 ld.global.u32 %r12,[%rd4+4];
 ld.global.u32 %r13,[%rd5];
 ld.global.u32 %r14,[%rd5+4];
 // Two independent 16-bit lanes for bytes 0 and 2.
 and.b32 %r15,%r11,0x00ff00ff;
 and.b32 %r16,%r12,0x00ff00ff;
 and.b32 %r17,%r13,0x00ff00ff;
 and.b32 %r18,%r14,0x00ff00ff;
 add.u32 %r15,%r15,%r16;
 add.u32 %r15,%r15,%r17;
 add.u32 %r15,%r15,%r18;
 shr.u32 %r15,%r15,2;
 and.b32 %r15,%r15,0x00ff00ff;
 shr.u32 %r11,%r11,8;
 shr.u32 %r12,%r12,8;
 shr.u32 %r13,%r13,8;
 shr.u32 %r14,%r14,8;
 and.b32 %r11,%r11,0x00ff00ff;
 and.b32 %r12,%r12,0x00ff00ff;
 and.b32 %r13,%r13,0x00ff00ff;
 and.b32 %r14,%r14,0x00ff00ff;
 add.u32 %r11,%r11,%r12;
 add.u32 %r11,%r11,%r13;
 add.u32 %r11,%r11,%r14;
 shr.u32 %r11,%r11,2;
 and.b32 %r11,%r11,0x00ff00ff;
 shl.b32 %r11,%r11,8;
 or.b32 %r15,%r15,%r11;
 mul.wide.u32 %rd6,%r8,%r1;
 shl.b32 %r19,%r7,2;
 cvt.u64.u32 %rd7,%r19;
 add.u64 %rd8,%rd1,%rd6;
 add.u64 %rd8,%rd8,%rd7;
 st.global.u32 [%rd8],%r15;
 DONE: ret;
}
'''
def cuda(s):
    s=sub(s,"    CuLaunch launch{};","    CuLaunch launch{}; void* halfModule{}; void* halfFunction{};")
    s=sub(s,"captureWidth_=width_=captureWidth;captureHeight_=height_=captureHeight;",
            "captureWidth_=captureWidth;captureHeight_=captureHeight;width_=captureWidth/2;height_=captureHeight/2;")
    s=sub(s,"rawPitchBytes<uint64_t(width_)*4","rawPitchBytes<uint64_t(captureWidth_)*4")
    s=sub(s,"        if(!InitCudaInterop())break;",'''        if(!InitCudaInterop())break;
        c.moduleLoad=Function<CudaApi::CuModuleLoad>(cudaLibrary_,"cuModuleLoadData");
        c.moduleGet=Function<CudaApi::CuModuleGet>(cudaLibrary_,"cuModuleGetFunction");
        c.moduleUnload=Function<CudaApi::CuModuleUnload>(cudaLibrary_,"cuModuleUnload");
        c.launch=Function<CudaApi::CuLaunch>(cudaLibrary_,"cuLaunchKernel");
        static const char halfPtx[]=R"PTX('''+ptx+''')PTX";
        if(!c.moduleLoad||!c.moduleGet||!c.moduleUnload||!c.launch||
           c.moduleLoad(&c.halfModule,halfPtx)!=0||
           c.moduleGet(&c.halfFunction,c.halfModule,"HalfABGR")!=0) {
            if(log_)log_(L"JustFlow: half-resolution CUDA kernel load failed");
            break;
        }''')
    s=sub(s,"!v102::NativeImageFits(maxBytes,width_,height_,pitch)","!v102::NativeImageFits(maxBytes,captureWidth_,captureHeight_,pitch)")
    s=sub(s,"    ofaPitch=0;\n    if(!ready_", "    ofaPitch=0;\n    if(activate){reason=L\"Half-resolution OFA cannot alias native capture\";return false;}\n    if(!ready_")
    a=s.index("    if(cudaSourcePointers_[index]==cudaRawPointers_[index] &&",s.index("bool NvofBridge::CacheCudaInputLocked"))
    b=s.index("    if(cudaSourcePointers_[index]!=cudaRawPointers_[index] ||",a)
    s=s[:a]+'''    auto src=cudaRawPointers_[index],dst=cudaSourcePointers_[index];
    UINT sp=UINT(cudaRawPitch_),dp=UINT(cudaSourcePitches_[index]),hw=width_,hh=height_;
    void* args[]={&src,&dst,&sp,&dp,&hw,&hh};
    if(!cudaApi_->halfFunction||cudaApi_->launch(cudaApi_->halfFunction,
        (hw+15)/16,(hh+15)/16,1,16,16,1,0,RawPrepStream(),args,nullptr)!=0)return false;
'''+s[b:]
    s=sub(s,"inParams.disableTemporalHints=contiguous?NV_OF_FALSE:NV_OF_TRUE;","inParams.disableTemporalHints=NV_OF_TRUE;")
    s=sub(s,"            if(cudaMotionModule_&&c.moduleUnload)c.moduleUnload(cudaMotionModule_);","            if(c.halfModule&&c.moduleUnload)c.moduleUnload(c.halfModule);\n            c.halfModule=c.halfFunction=nullptr;\n            if(cudaMotionModule_&&c.moduleUnload)c.moduleUnload(cudaMotionModule_);")
    s=s.replace("native 100%, 4x4 FAST cost OFF","50% width and height, 4x4 FAST cost OFF").replace("invalid native-100 input or context","invalid half-resolution input or context")
    return s
edit("nvof_cuda_bridge.cpp",cuda)

def bridge(s):
    s=sub(s,"rw=(UINT(capture.Width)+nvofGrid-1)/nvofGrid;rh=(capture.Height+nvofGrid-1)/nvofGrid;",
      "rw=(UINT(capture.Width)/2+nvofGrid-1)/nvofGrid;rh=(UINT(capture.Height)/2+nvofGrid-1)/nvofGrid;")
    return sub(s,"nvof.SetTemporalHintsEnabled(!needWarpConfidence);","nvof.SetTemporalHintsEnabled(false);")
edit("dlss_bridge.cpp",bridge)

# Preserve app's existing capture/present and native color history; ensure
# half-size OFA cannot select the native alias route.
def main(s):
    s=sub(s,"d.independentCudaHistory=gV107IndependentCudaHistory;","d.independentCudaHistory=true;")
    s=sub(s,"if(gDLSS.MotionAnalysisWidth()!=width || gDLSS.MotionAnalysisHeight()!=height)",
      "if(gDLSS.MotionAnalysisWidth()!=width/2 || gDLSS.MotionAnalysisHeight()!=height/2)")
    s=sub(s,'throw std::runtime_error("V52 CUDA NvOFA input was not native 100%; no fallback.");',
      'throw std::runtime_error("JustFlow Half4: CUDA NvOFA input was not 50% width and height; no fallback.");')
    s=s.replace("native 100% only.","50% OFA input only; native output.")
    s=s.replace("native 100% NvOFA.","half-resolution NvOFA.")
    return s
edit("main.cpp",main)
print("JustFlow half-resolution 4x4 patch applied")


# Optional NVIDIA LateWarp after JustFlow extrapolation, with no change to
# the default OFF path.  UI setting is forwarded to the separate GPU process.
(root/"justflow-native-latewarp.h").write_text(Path("justflow-native-latewarp.h").read_text(encoding="utf-8"),encoding="utf-8")
def late_main(s):
    s=sub(s,"IDC_DYNAMIC_TARGET=108","IDC_DYNAMIC_TARGET=108, IDC_JF_LATEWARP=109")
    s=sub(s,"static constexpr bool v130WarpEnabled_=false;","bool v130WarpEnabled_=false;")
    s=sub(s,"warp!=0 || grid!=4","warp>1 || grid!=4")
    s=sub(s,"engineDynamicTarget_=dynamicTarget;","engineDynamicTarget_=dynamicTarget;\n        v130WarpEnabled_=warp!=0;")
    s=sub(s,"    EnableWindow(dynamicTarget,FALSE);",'''    EnableWindow(dynamicTarget,FALSE);
    auto late=CreateWindowW(L"BUTTON",L"NVIDIA LateWarp",WS_CHILD|WS_VISIBLE|WS_TABSTOP|BS_AUTOCHECKBOX,
        363,115,198,32,control_,reinterpret_cast<HMENU>(IDC_JF_LATEWARP),instance_,nullptr);
    SetWindowTheme(late,L"DarkMode_Explorer",nullptr);
    SendMessageW(late,BM_SETCHECK,v130WarpEnabled_?BST_CHECKED:BST_UNCHECKED,0);''')
    s=sub(s,"    if(!engineMode_) {\n        StartEngineProcess(target,static_cast<UINT>(selectedMultiplier));",
        '''    if(!engineMode_) {
        v130WarpEnabled_=SendDlgItemMessageW(control_,IDC_JF_LATEWARP,BM_GETCHECK,0,0)==BST_CHECKED;
        StartEngineProcess(target,static_cast<UINT>(selectedMultiplier));''')
    s=sub(s,'+L" 0 4 "+engineStopEventName_;','+L" "+std::to_wstring(v130WarpEnabled_?1:0)+L" 4 "+engineStopEventName_;')
    s=s.replace("EnableWindow(GetDlgItem(control_, IDC_MULTIPLIER), FALSE);",
        "EnableWindow(GetDlgItem(control_, IDC_MULTIPLIER), FALSE);EnableWindow(GetDlgItem(control_, IDC_JF_LATEWARP),FALSE);")
    s=s.replace("EnableWindow(GetDlgItem(control_, IDC_MULTIPLIER), TRUE);",
        "EnableWindow(GetDlgItem(control_, IDC_MULTIPLIER), TRUE);EnableWindow(GetDlgItem(control_, IDC_JF_LATEWARP),TRUE);")
    s=sub(s,"if(v130WarpEnabled_)d.v130Warp.Init(d.device.Get(),d.backBuffers[0].Get(),v132Native_);",
        '''if(v130WarpEnabled_){
                d.v130Warp.Init(d.device.Get(),d.backBuffers[0].Get(),true,d.queue.Get());
                gLog.Write(L"JustFlow native NGX LateWarp ON: real and generated images; estimated residual camera pose.");
            }''')
    # Do not create additional repeated images merely because the warp is on.
    s=sub(s,"if(v130WarpEnabled_)nextWarp=v133::NextWarp(submitTime,minStep);","nextWarp=0; // no repeated-output latewarp cadence")
    # Preserve timing admission for predictions even with post-extrapolation warp.
    s=s.replace("if(!v130WarpEnabled_ && realGuardEnd(finalNow.QuadPart))continue;","if(realGuardEnd(finalNow.QuadPart))continue;")
    s=sub(s,"    DestroyDx12(d);\n    if(v132Native_)","    d.v130Warp.ShutdownNative();\n    DestroyDx12(d);\n    if(v132Native_)")
    return s
edit("main.cpp",late_main)

def late_compositor(s):
    s=sub(s,'#include "dlss_bridge.h"','#include "dlss_bridge.h"\n#include "justflow-native-latewarp.h"')
    s=sub(s,"static constexpr UINT Ring=4, TexCount=5;","static constexpr UINT Ring=4, TexCount=6;")
    s=sub(s,"ComPtr<ID3D12PipelineState> warp_, maskPso_;","ComPtr<ID3D12PipelineState> warp_, maskPso_, nativeComposite_;\n    JfNativeLatewarp native_;")
    s=sub(s,"Texture2D<float4> protectOld:register(t4);","Texture2D<float4> protectOld:register(t4);\nTexture2D<float4> nativeWarp:register(t5);")
    s=sub(s,')V130";','''float4 PSNative(V i):SV_Target {
    float2 u=i.uv;
    float4 base=picture.SampleLevel(bilinear,u,0);
    float2 centerPixels=abs((u-.5)/pixel);
    float protect=max(protectNow.SampleLevel(bilinear,u,0).r,
        max(centerPixels.x,centerPixels.y)<46?centerGuard(u):0);
    float4 warped=nativeWarp.SampleLevel(bilinear,u,0);
    return lerp(warped,base,smoothstep(.25,.73,protect));
}
)V130";''')
    s=sub(s,"void Init(ID3D12Device* dev,ID3D12Resource* back,bool nativeMask=false) {",
        "void Init(ID3D12Device* dev,ID3D12Resource* back,bool nativeMask,ID3D12CommandQueue* queue) {")
    s=sub(s,"auto desc=back->GetDesc();w_=UINT(desc.Width);h_=desc.Height;",
        "auto desc=back->GetDesc();w_=UINT(desc.Width);h_=desc.Height;\n        native_.Init(dev,queue,w_,h_,std::max(1u,w_/8),std::max(1u,h_/8));")
    s=sub(s,"mask_[1-i].Get()};","mask_[1-i].Get(),native_.Output()};")
    s=sub(s,'pso("PSWarp",desc.Format,warp_);pso("PSMask",md.Format,maskPso_);',
        'pso("PSWarp",desc.Format,warp_);pso("PSMask",md.Format,maskPso_);pso("PSNative",desc.Format,nativeComposite_);')
    s=sub(s,"bool HasCache() const {return haveCache_;}","bool HasCache() const {return false;} // no repeated presentation; warp only admitted images")
    s=sub(s,"ID3D12Resource* NativeMask() const","void ShutdownNative() noexcept {native_.Shutdown();}\n    ID3D12Resource* NativeMask() const")
    s=sub(s,"Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);draw(warp_.Get(),(cacheIsReal_?4:0)+index_,target);Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);",
        '''auto* input=cacheIsReal_?real_[index_].Get():cache_.Get();
        auto* mask=mask_[index_].Get();
        const auto npsr=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
        Barrier(l,input,Read,npsr);Barrier(l,mask,Read,npsr);
        native_.Evaluate(l,input,mask,p.dx,p.dy,p.tanX,p.tanY);
        Barrier(l,input,npsr,Read);Barrier(l,mask,npsr,Read);
        Barrier(l,native_.Output(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,Read);
        Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        draw(nativeComposite_.Get(),(cacheIsReal_?4:0)+index_,target);
        Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
        Barrier(l,native_.Output(),Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);''')
    return s
edit("v130_protected_warp.h",late_compositor)
print("Optional post-extrapolation NVIDIA LateWarp applied")
