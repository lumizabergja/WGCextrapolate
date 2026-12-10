from pathlib import Path
import re
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V9 quality anchor: "+a[:150]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
# Third protection mode uses existing real color pair, not another model.
# Read-only descriptors are immutable and use the same fenced history pair.
def fused(s):
    s=one(s,"Texture2D<float> previousHud:register(t3);",
          "Texture2D<float> previousHud:register(t3);\nTexture2D<float4> curRGB:register(t4);\nTexture2D<float4> prevRGB:register(t5);")
    s=one(s,"    float speed=length(v);",r"""    if((priorHudValid&4u)!=0){
        // Second-largest neighbor motion rejects one isolated OFA outlier.
        float l=length(lo),r=length(hi),u=length(up),d=length(dn);
        local=max(max(min(l,r),min(u,d)),min(max(l,r),max(u,d)))*scale;
    }
    float speed=length(v);""")
    s=one(s,"    bool stable=abs(cur-old)<=3./255.;",r"""    bool stable=abs(cur-old)<=3./255.;
    if((priorHudValid&4u)!=0){
        float3 c=curRGB.Load(int3(p,0)).rgb;
        float3 o=prevRGB.Load(int3(p,0)).rgb;
        float3 diff=abs(c-o);
        stable=stable&&max(diff.x,max(diff.y,diff.z))<=5./255.;
        // Color edges can be invisible in luma. Only spend neighbor RGB
        // reads on plausible stable foreground/UI candidates.
        if(stable&&(slow||stationary>.78)){
            [unroll]for(int k=0;k<4;++k){
                int2 qn=clamp(p+n[k],0,last);
                float3 cn=curRGB.Load(int3(qn,0)).rgb;
                float3 on=prevRGB.Load(int3(qn,0)).rgb;
                float3 e=abs(cn-c),t=abs(cn-on);
                edge=max(edge,max(e.x,max(e.y,e.z)));
                change=max(change,max(t.x,max(t.y,t.z)));
            }
        }
    }""")
    s=one(s,"    float score=stable?max(confidence,max(0.,prior-.10)):0.;",
          "    float decay=(priorHudValid&4u)!=0?(change>.025?.18:.07):.10;\n    float score=stable?max(confidence,max(0.,prior-decay)):0.;")
    return s
edit(assets/"expand-protect-fused.hlsl",fused)
def extrap(s):
    a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
    s=s[:a]+fused(s[a:b])+s[b:]
    s=one(s,"hd.NumDescriptors=NvofBridge::kFlowSlots*2*7;","hd.NumDescriptors=NvofBridge::kFlowSlots*2*9;")
    s=one(s,"cr[0].NumDescriptors=4;","cr[0].NumDescriptors=6;")
    s=one(s,"cr[1].OffsetInDescriptorsFromTableStart=4;","cr[1].OffsetInDescriptorsFromTableStart=6;")
    s=one(s,"const UINT offset=(slot*2+index)*7;","const UINT offset=(slot*2+index)*9;")
    s=one(s,"jf::Srv(dev,hud_[1-index].Get(),cpu);cpu.ptr+=stride_;",
          "jf::Srv(dev,hud_[1-index].Get(),cpu);cpu.ptr+=stride_;\n        jf::Srv(dev,color_[index].Get(),cpu);cpu.ptr+=stride_;\n        jf::Srv(dev,color_[1-index].Get(),cpu);cpu.ptr+=stride_;")
    return one(s,"(jf::adaptiveProtection?2u:0u)};","(jf::adaptiveProtection?2u:0u)|(jf::protectionMode==2?4u:0u)};")
edit(root/"v117_extrapolation.h",extrap)
edit(root/"jf_original.h",lambda s:one(s,"inline bool adaptiveProtection=true;","inline bool adaptiveProtection=true;\ninline unsigned protectionMode=2;"))
edit(root/"main.cpp",lambda s:one(s,'    jf::adaptiveProtection=GetPrivateProfileIntW(L"LateWarp",L"adaptive_native_protection",1,mouseIni.c_str())!=0;',
    '''    jf::protectionMode=std::min<UINT>(2,GetPrivateProfileIntW(L"LateWarp",L"adaptive_native_protection",2,mouseIni.c_str()));
    jf::adaptiveProtection=jf::protectionMode!=0;'''))
edit(Path("fg/FrameWarp.ini"),lambda s:one(s,"; 1 = V8 shared binary adaptive protection, 0 = original V7 protection. Restart FG after changing.\nadaptive_native_protection=1",
    "; 0 = V7 original, 1 = V8 adaptive, 2 = V9 RGB adaptive. Restart FG after changing.\nadaptive_native_protection=2"))

# Improve the actual depth overlay: interpolate only across a coherent
# depth footprint; reject occlusion/discontinuity candidates instead of
# smearing depth. Retain the existing flow-derived proxy at rejected pixels.
def depth(s):
    s=one(s,"float3 old=ToView(ToWorld(ray,newYaw,newPitch),oldYaw,oldPitch);",
        "float3 old=ToView(ToWorld(ray,newYaw,newPitch),oldYaw,oldPitch);")
    s=one(s," m=clamp(m/old.z,.1,1000.);",r""" // Edge-safe bilinear reconstruction of the metric map.
 int2 a=int2(floor(pos));float2 f=frac(pos);
 float4 z4=float4(Z(a),Z(a+int2(1,0)),Z(a+int2(0,1)),Z(a+int2(1,1)));
 if(any(!isfinite(z4))||any(z4<=0)||any(abs(z4-m)>max(.2,m*maxJump)))return;
 m=lerp(lerp(z4.x,z4.y,f.x),lerp(z4.z,z4.w,f.x),f.y);
 m=clamp(m/old.z,.1,1000.);""")
    # Separate age from camera turn: stale geometry is admitted only for
    # smaller pose changes. This does not estimate true object movement.
    s=one(s,"        if(angle>.06||tx<=0||ty<=0)return false;",
        """        const double ageMs=1000.*double(stamp-b.stamp)/double(freq_);
        const double angleLimit=.06-.035*std::clamp(ageMs/50.,0.,1.);
        if(angle>angleLimit||tx<=0||ty<=0)return false;""")
    # Measured worker time and applied depth ratio are diagnostic only;
    # never wait for a query or log on each present.
    s=one(s,"    UINT64 lastPrepFence_=0;","    UINT64 lastPrepFence_=0;\n    UINT64 accepted_=0,attempted_=0;\n    LONGLONG lastReport_=0;")
    s=one(s,"        if(!Active())return false;\n        const int i=published_", """        if(!Active())return false;
        ++attempted_;
        const auto now=Now();
        if(!lastReport_)lastReport_=now;
        if(now-lastReport_>=freq_*5){
            char line[192]{};
            sprintf_s(line,"FG V9 depth: accepted %llu/%llu; inference wall EMA %.3f ms\\n",
                static_cast<unsigned long long>(accepted_),static_cast<unsigned long long>(attempted_),
                1000.*double(inferTicks_.load(std::memory_order_acquire))/double(freq_));
            OutputDebugStringA(line);lastReport_=now;accepted_=attempted_=0;
        }
        const int i=published_""")
    s=one(s,"b.lastRead=done;\n        return true;","b.lastRead=done;++accepted_;\n        return true;")
    return one(s,"#include <string>","#include <string>\n#include <cstdio>")
edit(root/"jf_ai_depth.h",depth)
h=(root/"jf_ai_depth.h").read_text(encoding="utf-8")
for name,body in re.findall(r'char (prepShader|postShader)\[\]=R"HLSL\((.*?)\)HLSL";',h,re.S):
    (assets/("v6-"+name+".hlsl")).write_text(body,encoding="utf-8")

# Reject divergent synthetic motion anchors rather than clamping a
# disoccluded extrapolated ray to an unrelated border pixel. Keep finite
# original flow at the destination as the conservative fallback.
def geom(s):
    a=" float2 a=p;\n [unroll] for(int i=0;i<2;++i)a=p+max(alpha,0.)*Flow(int2(round(a)));\n return clamp(a,0,float2(ww-1,wh-1));"
    b=r""" float2 a=p;
 const float2 bounds=float2(ww-1,wh-1);
 [unroll] for(int i=0;i<2;++i){
    float2 v=Flow(int2(round(a)));
    if(!all(isfinite(v)))return p;
    float2 q=p+max(alpha,0.)*v;
    if(any(q<0.)||any(q>bounds))return p;
    a=q;
 }
 // Reject large fixed-point error at disocclusions or motion boundaries.
 float2 check=p+max(alpha,0.)*Flow(int2(round(a)));
 if(!all(isfinite(check))||length(check-a)>2.0)return p;
 return a;"""
    if a not in s: raise RuntimeError("V9 geometry anchor missing")
    return s.replace(a,b)
edit(root/"jf_finals_geometry.h",geom)
for n in ["finals-motion.hlsl","finals-depth.hlsl"]:edit(assets/n,geom)
print("V9 RGB adaptive mode, robust local motion evidence, confidence-aware depth reconstruction and age gate, finite synthetic geometry guards, nonblocking depth timing diagnostics.")
