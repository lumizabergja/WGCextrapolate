"""Native-only NGX LateWarp output on each admitted presentation.
External capture, estimated camera, flat depth, no image protection.
No game injection, no fabricated engine data, no future-input synthesis.
"""
from pathlib import Path
import re
root=Path("fg/source"); assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1, "every-frame anchor mismatch: "+a[:140]+" ("+str(s.count(a))+")"
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Keep ABI and dense flow expansion; turn off the last static-pixel mask.
def fused(s):
    a=s.index("bool Stationary(");b=s.index("[numthreads(16,8,1)]",a)
    s=s[:a]+s[b:]
    return sub(s,"weightOut[id.xy]=Stationary(int2(id.xy),v)?1.:0.;","weightOut[id.xy]=0;")
def extrap(s):
    a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
    s=s[:a]+fused(s[a:b])+s[b:]
    return s
edit(assets/"expand-protect-fused.hlsl",fused)
edit(root/"v117_extrapolation.h",extrap)

# Every frame uses the native result. Leave the old sanitize shader compiled
# for the existing test manifest, but it cannot run.
def compositor(s):
    s=sub(s,"JfNativeLatewarp native_;","JfNativeLatewarp native_; ID3D12Resource* nativeFlow_[2]{};")
    s=sub(s,"workW_=UINT(flow0->GetDesc().Width);workH_=flow0->GetDesc().Height;",
      """nativeFlow_[0]=flow0;nativeFlow_[1]=flow1;
        workW_=UINT(flow0->GetDesc().Width);workH_=flow0->GetDesc().Height;
        for(auto* flow:nativeFlow_){
            const auto fd=flow->GetDesc();
            if(fd.Format!=DXGI_FORMAT_R16G16_FLOAT||fd.Width!=workW_||fd.Height!=workH_)
                throw std::runtime_error("Native LateWarp requires dense RG16F optical flow");
        }""")
    a=s.index("float4 PSNative(V i):SV_Target{");b=s.index("float4 PSSanitize",a)
    s=s[:a]+"float4 PSNative(V i):SV_Target{return nativeWarp.Load(int3(int2(i.p.xy),0));}\n"+s[b:]
    s=sub(s,"const bool measure=costReadback_!=nullptr&&(p.dx!=0.f||p.dy!=0.f);",
      "const bool measure=costReadback_!=nullptr;")
    a=s.index("        if(real)haveReal_=true;")
    b=s.index("        if(measure){",a)
    s=s[:a]+r'''        if(real)haveReal_=true;
        auto* input=cacheIsReal_?real_[index_].Get():cache_.Get();
        const auto npsr=D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
        // Dense NVOFA is backwards in source pixels, not engine motion.
        // Only a completed matching real pair is passed to NGX.
        ID3D12Resource* mv=p.historyValid>.5f?nativeFlow_[UINT(p.keyR)]:nullptr;
        Barrier(l,input,Read,npsr);
        if(mv)Barrier(l,mv,Read,npsr);
        native_.Evaluate(l,input,nullptr,p.dx,p.dy,p.tanX,p.tanY,mv);
        if(mv)Barrier(l,mv,npsr,Read);
        Barrier(l,input,npsr,Read);
        Barrier(l,native_.Output(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,Read);
        Barrier(l,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_RENDER_TARGET);
        draw(nativeComposite_.Get(),(cacheIsReal_?4:0)+index_,target);
        Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);
        Barrier(l,native_.Output(),Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
'''+s[b:]
    # Legacy mask descriptors stay allocated for ABI; no mask PSO or dispatch.
    s=re.sub(r'(?m)^\s*maskPass_\.Init\([^\n]*\);\n','\n',s)
    s=re.sub(r'(?m)^\s*maskPass_\.Bind\([^\n]*\);\n','\n',s)
    assert "maskPass_.Run(" not in s
    return s
edit(root/"v130_protected_warp.h",compositor)

def native(s):
    s=sub(s,"float yaw,float pitch,float tx,float ty){",
      "float yaw,float pitch,float tx,float ty,ID3D12Resource* observedMotion){")
    s=sub(s,'p->Set("MotionVectors",motion_.Get());','p->Set("MotionVectors",observedMotion?observedMotion:motion_.Get());')
    # Resource changes invalidate registration even on cached reprojection.
    s=sub(s,"ID3D12Resource* registeredMask_{};","ID3D12Resource* registeredMask_{};ID3D12Resource* registeredMotion_{};")
    s=sub(s,"registeredColor_=registeredMask_=nullptr;","registeredColor_=registeredMask_=registeredMotion_=nullptr;")
    s=sub(s,"registeredMask_!=mask){","registeredMask_!=mask||registeredMotion_!=observedMotion){")
    s=sub(s,"registeredMask_=mask;}","registeredMask_=mask;registeredMotion_=observedMotion;}")
    return s
edit(root/"justflow-native-latewarp.h",native)

def main(s):
    # Force native on in both parent and engine. No silent fallback.
    assert s.count("v130WarpEnabled_=false;")==3
    s=s.replace("v130WarpEnabled_=false;","v130WarpEnabled_=true;")
    # Avoid double camera correction. The final native pass owns mouse input.
    a='jf::mouseFrames=GetPrivateProfileIntW(L"MouseFrames",L"enabled",1,mouseIni.c_str())!=0;'
    s=sub(s,a,"jf::mouseFrames=false;")
    s=sub(s,"bool learned=MousePredict(latestTime,lateNow.QuadPart,sx,sy);",
      "bool learned=MousePredict(latestTime,lateNow.QuadPart,sx,sy,false);")
    # Reject stale vectors at registration; real frames never wait for OFA.
    a="if(jfValid[k] && jfObserved[k]==motionReady[k] &&"
    s=sub(s,a,"if(jfValid[k] && jfObserved[k]==motionReady[k] && jfT1[k]==latestTime &&")
    s=sub(s,"if(doWarp && jfFlow>=0)historyReadDone[jfFlow]=warpDone;",
      "if(jfFlow>=0)historyReadDone[jfFlow]=warpDone;")
    # 90-degree horizontal FOV at 4:3 -> tan(vertical/2)=.75.
    # User can change FOV for a different game. Use SOURCE aspect for
    # projection, OUTPUT dimensions for displacement (including stretch).
    a="const float focal=float(d.height)*.5f/tanf(60.f*.00872664626f);\n                    const float ty=tanf(60.f*.00872664626f),tx=ty*float(d.width)/d.height;"
    b="""const float ty=tanf(jf::nativeVerticalFov*.00872664626f);
                    const float tx=ty*float(d.sourceWidth)/d.sourceHeight;
                    const float focalX=float(d.width)*.5f/tx,focalY=float(d.height)*.5f/ty;"""
    s=sub(s,a,b)
    s=sub(s,"doWarp?atanf(-sx/focal):0.f,doWarp?atanf(-sy/focal):0.f,",
      "doWarp?atanf(-sx/focalX):0.f,doWarp?atanf(-sy/focalY):0.f,")
    s=sub(s,"    jf::rectCount=0;","    jf::rectCount=0;\n    jf::nativeVerticalFov=float(std::clamp<UINT>(GetPrivateProfileIntW(L\"LateWarp\",L\"vertical_fov\",74,mouseIni.c_str()),30,120));")
    return s
edit(root/"main.cpp",main)
edit(root/"jf_warp_bound.h",lambda s:sub(s,"namespace jf {","namespace jf {\ninline float nativeVerticalFov=74.f;"))
def ini(s):
    s=sub(s,"[LateWarp]\n","[LateWarp]\n; Native NGX on all admitted frames; CS2 unzoomed approximate vertical FOV.\nvertical_fov=74\n")
    s=s.replace("prediction_ms=3","prediction_ms=0")
    return s
edit(Path("fg/FrameWarp.ini"),ini)
print("Native every-frame NGX experiment; raw output only; no masks; matching dense flow; flat depth; actual input; no double mouse warp.")
