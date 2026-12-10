from pathlib import Path
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("1x1 motion-only anchor: "+a[:150]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
def cuda(s):
    s=one(s,"requestedGrid!=2||","requestedGrid!=1||")
    s=one(s,"init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_2;","init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_1;")
    # 1x1 bypasses the existing 2x2-only learned refinement.
    return s.replace("native GRAY8, 2x2 FAST cost OFF","native GRAY8, 1x1 FAST cost OFF").replace("native 2x2 OFA remains active","native 1x1 OFA remains active")
edit("nvof_cuda_bridge.cpp",cuda)
edit("dlss_bridge.cpp",lambda s:one(s,'if (nvofGrid!=2) throw std::runtime_error("JustFlow FG requires native NvOFA 2x2 FAST.");','if (nvofGrid!=1) throw std::runtime_error("JustFlow FG requires native NvOFA 1x1 FAST.");'))
def main(s):
    for a,b in [("UINT nvofGrid_{2};","UINT nvofGrid_{1};"),("warp=0,grid=2;","warp=0,grid=1;"),("warp>1 || grid!=2","warp>1 || grid!=1"),("nvofGrid_=2; // Full native GRAY8, 2x2 FAST.","nvofGrid_=1; // Full native GRAY8, 1x1 FAST."),('+L" 2 "+engineStopEventName_;','+L" 1 "+engineStopEventName_;')]:
        s=one(s,a,b)
    s=s.replace("2x2 FAST","1x1 FAST")
    # Disable fixed/manual masks irrespective of any saved UI settings.
    s=s.replace("jf::LoadRects(mouseIni);","jf::rectCount=0;")
    return s
edit("main.cpp",main)
# Full-resolution native optical flow: no bilinear mixing of motion cells,
# no half-pixel dead-zone. Native S10.5 fixed point has exact zero.
def fused(s):
    a=s.index(" const int2 limit=int2(fw-1,fh-1);")
    b=s.index(" v=float2(f16tof32",a)
    s=s[:a]+r''' const int2 limit=int2(fw-1,fh-1);
 const int2 p=clamp(int2((float2(id.xy)+.5)*float2(gw,gh)/float2(w,h)),int2(0,0),limit);
 float2 v=ReadFlow(p)/32.*float2(w,h)/float2(gw,gh);
'''+s[b:]
    s=one(s," const float confidence=HudConfidence(int2(id.xy));\n hudOut[id.xy]=confidence;\n weightOut[id.xy]=max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));",r''' // No semantic/appearance HUD or viewmodel protection.
 // Use only raw flow magnitudes and the same 10% local-median rule.
 float samples[8];
 const int2 offsets[8]={int2(-24,0),int2(24,0),int2(0,-24),int2(0,24),
                        int2(-17,-17),int2(17,-17),int2(-17,17),int2(17,17)};
 [unroll] for(int k=0;k<8;++k)
   samples[k]=length(ReadFlow(clamp(p+offsets[k],int2(0,0),limit))/32.*float2(w,h)/float2(gw,gh));
 [unroll] for(int i=0;i<7;++i){
   [unroll] for(int j=i+1;j<8;++j){
     float lo=min(samples[i],samples[j]),hi=max(samples[i],samples[j]);
     samples[i]=lo;samples[j]=hi;
   }
 }
 const float reference=.5*(samples[3]+samples[4]);
 const float speed=length(v);
 hudOut[id.xy]=0.;
 weightOut[id.xy]=(speed==0. || (reference>0. && speed<=.10*reference))?1.:0.;''')
    return s
p=root/"v117_extrapolation.h"
s=p.read_text(encoding="utf-8")
a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
shader=fused(s[a:b]);s=s[:a]+shader+s[b:]
# Fixed center and rectangles not passed to extrapolation, even if UI
# contains old settings. Existing motion-weight consumer is unchanged.
s=s.replace("jf::rectCount,jf::GrayW(w_)","0u,jf::GrayW(w_)").replace("float(jf::centerRadius),float(jf::centerFeather)","0.f,0.f")
p.write_text(s,encoding="utf-8")
(assets/"expand-protect-fused.hlsl").write_text(shader,encoding="utf-8")
for p in [root/"jf_original.h",assets/"nowarp.hlsl"]:
    s=p.read_text(encoding="utf-8")
    s=one(s," const float reference=local>1.?local:sqrt(gg);"," const float reference=local>0.?local:sqrt(gg);")
    s=one(s," const float hold=(reference>1. && speed<=.10*reference)?1.:0.;"," const float hold=(speed==0. || (reference>0. && speed<=.10*reference))?1.:0.;")
    p.write_text(s,encoding="utf-8")
def composite(s):
    a=s.index("float4 PSNative(V i):SV_Target{");b=s.index("float4 PSSanitize",a)
    s=s[:a]+r'''float4 PSNative(V i):SV_Target{
    const int2 p=int2(i.p.xy);
    const float4 base=picture.Load(int3(p,0));
    [branch] if(all(delta==0.0)||MaskAt(p)>.5)return base;
    return float4(nativeWarp.Load(int3(p,0)).rgb,1);
}
'''+s[b:]
    s=s.replace("jf::rectCount","0u").replace("jf::centerRadius","0u").replace("jf::centerFeather","0u")
    return s
edit("v130_protected_warp.h",composite)
# Update standalone reference expansion grid to match actual native grid.
p=assets/"expand.hlsl"
s=p.read_text(encoding="utf-8")
# The reference shader already accepts grid as a constant.
p.write_text(s,encoding="utf-8")
print("Native 1x1 FAST requested, exact-zero/10% motion-only masks. Semantic HUD confidence and fixed region restoration disabled. Native NGX and geometric depth retained.")
