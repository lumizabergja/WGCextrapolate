from pathlib import Path
import re
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("shared mask anchor "+a[:120]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# The existing fused native 1x1 motion pass owns the binary mask. The
# NGX R8 mask is only a format/extent adapter, not a second classifier.
copy=r'''
Texture2D<float2> unusedMotion:register(t0);
Texture2D<float> sharedProtection:register(t1);
RWTexture2D<float> dst:register(u0);
cbuffer C:register(b0){uint ww,wh,mw,mh;float gx,gy;uint hudValid;};
[numthreads(8,8,1)]
void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=mw||id.y>=mh)return;
 uint sw,sh;sharedProtection.GetDimensions(sw,sh);
 int2 p=clamp(int2((float2(id.xy)+.5)*float2(sw,sh)/float2(mw,mh)),int2(0,0),int2(sw-1,sh-1));
 dst[id.xy]=sharedProtection.Load(int3(p,0))>.5?1.:0.;
}
'''
def helper(s):
    a=s.index('inline constexpr char nowarpShader[]=R"JFHLSL(')+len('inline constexpr char nowarpShader[]=R"JFHLSL(')
    b=s.index(')JFHLSL";',a)
    s=s[:a]+copy+s[b:]
    return one(s,"inline UINT rectCount=0;","inline bool nativeFrameWarp=false; // separate from V1 compositor\ninline UINT rectCount=0;")
edit("jf_original.h",helper)
(assets/"nowarp.hlsl").write_text(copy,encoding="utf-8")

def extrap(s):
    s=one(s,"ID3D12Resource* Hud(UINT i)const{return hud_[i].Get();}","ID3D12Resource* Hud(UINT i)const{return hud_[i].Get();}\n    ID3D12Resource* Protection(UINT i)const{return weight_[i].Get();}")
    # If a noncached compute variant is ever selected, fail closed rather
    # than run the obsolete appearance-based StaticWeight/HudConfidence.
    a="        const float confidence=HudConfidence(int2(id.xy));"
    if a in s:
        s=one(s,a+"\n        hudOut[id.xy]=confidence;\n        ws=max(StaticWeight(uv,duv),smoothstep(.65,.95,confidence));\n        weightOut[id.xy]=ws;","        hudOut[id.xy]=0.;\n        ws=1.;\n        weightOut[id.xy]=ws;")
    else:
        raise RuntimeError("Expected legacy noncached compute shader")
    return s
edit("v117_extrapolation.h",extrap)
p=assets/"warp-native-center.hlsl"
s=p.read_text(encoding="utf-8")
s=one(s,"        const float confidence=HudConfidence(int2(id.xy));\n        hudOut[id.xy]=confidence;\n        ws=max(StaticWeight(uv,duv),smoothstep(.65,.95,confidence));\n        weightOut[id.xy]=ws;","        hudOut[id.xy]=0.;\n        ws=1.;\n        weightOut[id.xy]=ws;")
p.write_text(s,encoding="utf-8")

def main(s):
    # Keep the V1 scheduler and alternate texture ownership unchanged.
    assert "static constexpr bool v130WarpEnabled_=true;" in s
    s=one(s,"engineDynamicTarget_=dynamicTarget;","engineDynamicTarget_=dynamicTarget;\n        jf::nativeFrameWarp=warp!=0;")
    s=one(s,"+std::to_wstring(v130WarpEnabled_?1:0)+L\" 1 \"+engineStopEventName_;","+std::to_wstring(jf::nativeFrameWarp?1:0)+L\" 1 \"+engineStopEventName_;")
    s=one(s,"    EnableWindow(dynamicTarget,FALSE);",'''    EnableWindow(dynamicTarget,FALSE);
    auto late=CreateWindowW(L"BUTTON",L"Reflex 2 Frame Warp",WS_CHILD|WS_VISIBLE|WS_TABSTOP|BS_AUTOCHECKBOX,
        363,115,198,32,control_,reinterpret_cast<HMENU>(IDC_JF_LATEWARP),instance_,nullptr);
    SetWindowTheme(late,L"DarkMode_Explorer",nullptr);
    SendMessageW(late,BM_SETCHECK,jf::nativeFrameWarp?BST_CHECKED:BST_UNCHECKED,0);''')
    s=one(s,"        StartEngineProcess(target,static_cast<UINT>(selectedMultiplier));","        jf::nativeFrameWarp=SendDlgItemMessageW(control_,IDC_JF_LATEWARP,BM_GETCHECK,0,0)==BST_CHECKED;\n        StartEngineProcess(target,static_cast<UINT>(selectedMultiplier));")
    for flag in ("TRUE","FALSE"):
        anchor="EnableWindow(GetDlgItem(control_, IDC_MULTIPLIER), "+flag+");"
        s=s.replace(anchor,anchor+"EnableWindow(GetDlgItem(control_,IDC_JF_LATEWARP),"+flag+");")
    s=one(s,"d.extrapolator.Hud(0),d.extrapolator.Hud(1));","d.extrapolator.Protection(0),d.extrapolator.Protection(1));")
    # Only admit a map from the exact current anchor AND completed fence.
    s=one(s,"if(jfFlow>=0 && jfT1[jfFlow]!=latestTime)jfFlow=-1;","if(jfFlow>=0 && (jfT1[jfFlow]!=latestTime || !motionReady[jfFlow] || jfWeightGeneration[jfFlow]!=motionReady[jfFlow] || d.v120HistoryFence->GetCompletedValue()<motionReady[jfFlow]))jfFlow=-1;")
    s=one(s,"const bool fresh=jf::mouseFrames && ageMs<=50. &&","const bool fresh=jf::nativeFrameWarp && jf::mouseFrames && ageMs<=50. &&")
    s=one(s,"V1 native NGX geometric relative depth trial; no custom warp fallback.","V1 shared 0-10% motion mask; optional native NGX Frame Warp.")
    # Do not schedule mouse-only extra refreshes when the checkbox is off.
    s,n=re.subn(r'(\b(?:const\s+)?bool\s+warpDue\s*=\s*)',r'\1jf::nativeFrameWarp && ',s,count=1)
    if n!=1: print("Note: warpDue declaration not matched; zero-pose identity still applies.")
    return s
edit("main.cpp",main)

def compositor(s):
    # Keep the existing two R8 runtime masks and generation cache, with
    # exact 0/1 values from the extrapolation mask instead of recomputation.
    a=s.index("        native_.Init(dev,queue,w_,h_,workW_,workH_);")
    b=s.index("\n        }",s.index("geoMotionPass_.Bind",a))+len("\n        }")
    s=s[:a]+"        if(jf::nativeFrameWarp){\n"+s[a:b]+"\n        }"+s[b:]
    # The OFF path binds an existing owned color resource, never NGX output.
    s=s.replace("mask_[1-i].Get(),native_.Output()};","mask_[1-i].Get(),(jf::nativeFrameWarp?native_.Output():cache_.Get())};")
    s=one(s,"            const bool nativeMove=p.dx!=0.f||p.dy!=0.f;","            const bool nativeMove=jf::nativeFrameWarp && (p.dx!=0.f||p.dy!=0.f);")
    # NGX output does not exist when OFF; transition only when evaluated.
    s=one(s,"            Barrier(l,native_.Output(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,Read);","            if(nativeMove)Barrier(l,native_.Output(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,Read);")
    s=one(s,"            Barrier(l,native_.Output(),Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);","            if(nativeMove)Barrier(l,native_.Output(),Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);")
    s=one(s,"    [branch] if(all(delta==0.0)||MaskAt(p)>.5)return base;","    [branch] if(all(delta==0.0))return base;\n    [branch] if(MaskAt(p)>.5)return realNow.Load(int3(p,0));")
    return s
edit("v130_protected_warp.h",compositor)
print("Shared 1x1 0-10% mask, exact real-pixel restore and optional native NGX UI. No separate semantic masks.")
