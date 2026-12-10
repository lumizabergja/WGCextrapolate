from pathlib import Path
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V13 V7 enhanced anchor: "+a[:150]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Mode 4 preserves the original V7 classifier, including soft static
# weights and temporal edge protection. Do not set the V8/V9/V12
# fused binary classification flags when this mode is selected.
edit(root/"jf_original.h",lambda s:one(s,"inline unsigned protectionMode=3;","inline unsigned protectionMode=4;\ninline bool additiveDepthProtection=true;"))
def main(s):
    s=one(s,'jf::protectionMode=std::min<UINT>(3,GetPrivateProfileIntW(L"LateWarp",L"adaptive_native_protection",3,mouseIni.c_str()));',
          'jf::protectionMode=std::min<UINT>(4,GetPrivateProfileIntW(L"LateWarp",L"adaptive_native_protection",4,mouseIni.c_str()));')
    s=one(s,"    jf::adaptiveProtection=jf::protectionMode!=0;",
          '''    jf::adaptiveProtection=jf::protectionMode>=1&&jf::protectionMode<=3;
    jf::additiveDepthProtection=GetPrivateProfileIntW(L"LateWarp",L"v7_additive_depth",1,mouseIni.c_str())!=0;''')
    # Calibrated pair camera reference is passed independently. The
    # original V7 global median used by the base mask remains unchanged.
    s=one(s,"if(jf::protectionMode==3&&jfFlow>=0&&jfT1[jfFlow]==latestTime){",
          "if(jf::protectionMode>=3&&jfFlow>=0&&jfT1[jfFlow]==latestTime){")
    s=one(s,"geoCamX,geoCamY,",
          "jf::protectionMode==4&&jfFlow>=0?jfMedianX[jfFlow]:geoCamX,jf::protectionMode==4&&jfFlow>=0?jfMedianY[jfFlow]:geoCamY,")
    s=one(s,"latestTime,cap,real?0.f:jfCacheResidualX,real?0.f:jfCacheResidualY,allowWarp);",
          "latestTime,cap,real?0.f:jfCacheResidualX,real?0.f:jfCacheResidualY,allowWarp,geoCamX,geoCamY);")
    return s
edit(root/"main.cpp",main)
edit(Path("fg/FrameWarp.ini"),lambda s:one(s,"; 0 = V7, 1 = V8, 2 = V9 RGB, 3 = V10 depth-assisted Warp. Restart FG after changing.\nadaptive_native_protection=3",
    "; 0 = V7, 1 = V8, 2 = V9, 3 = V10-V12, 4 = V13 additive V7 protection. Restart FG.\nadaptive_native_protection=4\n; 0 = keep only original V7 mask in mode 4.\nv7_additive_depth=1"))

# Pure rotational backward displacement, estimated from the calibrated
# center-pixel camera shift, not from individual object flow.
# Keep this separate from the V7 median reference.
rotation=r'''
float2 CameraAt(float2 p,uint w,uint h,float tx,float ty,float gx,float gy){
    float2 dims=float2(w,h);
    if(tx<=0.||ty<=0.||!all(isfinite(float2(gx,gy))))return float2(gx,gy);
    float yaw=atan(2.*gx*tx/dims.x),pitch=atan(2.*gy*ty/dims.y);
    if(abs(yaw)+abs(pitch)>.12)return float2(gx,gy);
    float2 uv=(p+.5)/dims;
    float3 ray=float3((2.*uv.x-1.)*tx,(1.-2.*uv.y)*ty,1.);
    float sy,cy,sp,cp;sincos(yaw,sy,cy);sincos(pitch,sp,cp);
    float3 q=float3(cy*ray.x+sy*(sp*ray.y+cp*ray.z),cp*ray.y-sp*ray.z,-sy*ray.x+cy*(sp*ray.y+cp*ray.z));
    if(q.z<=.1)return float2(gx,gy);
    float2 back=float2(.5+.5*q.x/(q.z*tx),.5-.5*q.y/(q.z*ty));
    float2 v=(back-uv)*dims;
    return all(isfinite(v))?v:float2(gx,gy);
}
'''
# Recompute V7's exact base decision before any extra depth check.
# Never load an R8 UAV (unsupported typed loads on some adapters).
# An additive shader writes the union, not a replacement mask.
shader=r'''
Texture2D<float2> mv:register(t0);
Texture2D<float> hud:register(t1);
Texture2D<float> depth:register(t2);
Texture2D<float> valid:register(t3);
RWTexture2D<float> dst:register(u0);
cbuffer C:register(b0){uint ww,wh,mw,mh;float gx,gy,tx,ty,cx,cy;};
'''+rotation+r'''
float Metric(int2 p){
 float z=depth.Load(int3(p,0));
 return .1*(1000./999.9)/max(1000./999.9-z,1.e-5);
}
bool OriginalV7(int2 p,int2 limit){
 const float2 g=float2(gx,gy);
 const float gg=dot(g,g);
 if(gg>1.&&dot(mv.Load(int3(p,0)),g)<.5*gg)return true;
 const float c=hud.Load(int3(p,0));
 if(c>=.65)return true;
 if(c>=.30){
    float n=0.;
    n=max(n,hud.Load(int3(clamp(p+int2(-1,0),0,limit),0)));
    n=max(n,hud.Load(int3(clamp(p+int2(1,0),0,limit),0)));
    n=max(n,hud.Load(int3(clamp(p+int2(0,-1),0,limit),0)));
    n=max(n,hud.Load(int3(clamp(p+int2(0,1),0,limit),0)));
    if(n>=.95)return true;
 }
 return false;
}
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=mw||id.y>=mh)return;
 int2 last=int2(ww-1,wh-1);
 int2 p=clamp(int2((float2(id.xy)+.5)*float2(ww,wh)/float2(mw,mh)),0,last);
 if(OriginalV7(p,last)){dst[id.xy]=1.;return;}
 if(valid.Load(int3(p,0))<.5){dst[id.xy]=0.;return;}
 float2 g=CameraAt(float2(p),ww,wh,tx,ty,cx,cy),v=mv.Load(int3(p,0));
 float gg=dot(g,g);
 // Local camera-relative deficit with strict near-depth support.
 // Uncertain or fast moving scenery is not an additional candidate.
 if(gg<4.||!all(isfinite(v))||dot(v,g)>=.40*gg||length(v)>.70*sqrt(gg)){dst[id.xy]=0.;return;}
 float z=Metric(p);
 if(!isfinite(z)||z<.1||z>1.0){dst[id.xy]=0.;return;}
 const int2 off[4]={int2(-1,0),int2(1,0),int2(0,-1),int2(0,1)};
 uint agree=0;
 [unroll]for(int k=0;k<4;++k){
   int2 q=clamp(p+off[k],0,last);
   if(valid.Load(int3(q,0))>.5&&abs(Metric(q)-z)<=max(.08,.15*z))++agree;
 }
 dst[id.xy]=agree>=3?1.:0.;
}
'''
(assets/"v13-additive-protection.hlsl").write_text(shader,encoding="utf-8")
(root/"jf_v13_protection.h").write_text('#pragma once\nnamespace jf {\ninline constexpr char additiveV7[]=R"V13MASK('+shader+')V13MASK";\n}\n',encoding="utf-8")

# Use the local camera field to separate a residual for the flow-derived
# depth proxy; retain full actual image flow for native NGX and FG.
# Mode 0-3 maintain the prior geometry behavior.
def depthProxy(s):
    s=one(s,"float tx,ty,gx,gy,alpha;};","float tx,ty,gx,gy,alpha;uint mw,mh,mode;float cx,cy;};")
    s=one(s,"RWTexture2D<float> dst:register(u0);",rotation+"\nRWTexture2D<float> dst:register(u0);")
    return one(s,"float2 g=float2(gx,gy);float n=length(g),z=1000.;",
          "float2 g=mode==4?CameraAt(a,ww,wh,tx,ty,cx,cy):float2(gx,gy);float n=length(g),z=1000.;")
edit(assets/"finals-depth.hlsl",depthProxy)
def geom(s):
    a=s.index('R"FDEPTH(')+len('R"FDEPTH(');b=s.index(')FDEPTH";',a)
    return s[:a]+depthProxy(s[a:b])+s[b:]
edit(root/"jf_finals_geometry.h",geom)

def compositor(s):
    s=one(s,'#include "jf_v10_protection.h"','#include "jf_v10_protection.h"\n#include "jf_v13_protection.h"')
    s=one(s,"float embeddedY=0.f,bool allowWarp=false){",
          "float embeddedY=0.f,bool allowWarp=false,float cameraX=0.f,float cameraY=0.f){")
    s=one(s,"aiDepth_.Init(dev,w_,h_,native_.Depth(),directory,Ring,jf::protectionMode==3,jf::temporalGeometry);",
          "aiDepth_.Init(dev,w_,h_,native_.Depth(),directory,Ring,jf::protectionMode>=3,jf::temporalGeometry);")
    s=one(s,"finalsDepth_.Init(dev,jf::finalsDepth,7,2);","finalsDepth_.Init(dev,jf::finalsDepth,12,2);")
    s=one(s,"depthProtectionReady_=jf::protectionMode==3&&aiDepth_.Active()&&aiDepth_.Validity();\n        if(depthProtectionReady_)depthProtection_.Init(dev,jf::depthProtection,6,2,4);",
          """depthProtectionReady_=(jf::protectionMode==3||(jf::protectionMode==4&&jf::additiveDepthProtection))&&aiDepth_.Active()&&aiDepth_.Validity();
        if(depthProtectionReady_){
            if(jf::protectionMode==4)depthProtection_.Init(dev,jf::additiveV7,10,2,4);
            else depthProtection_.Init(dev,jf::depthProtection,6,2,4);
        }""")
    # A previous additive mask must not survive expired depth.
    s=one(s,"if(jf::protectionMode==3||maskGeneration_[flowIndex]",
          "if((jf::protectionMode==3||(jf::protectionMode==4&&depthProtectionReady_))||maskGeneration_[flowIndex]")
    s=one(s,"UINT mw,mh,mode;} geo{","UINT mw,mh,mode;float cx,cy;} geo{")
    s=one(s,"maskW_,maskH_,jf::protectionMode};","maskW_,maskH_,jf::protectionMode,cameraX,cameraY};")
    s=one(s,"static_assert(sizeof(geo)==10*sizeof(float));","static_assert(sizeof(geo)==12*sizeof(float));")
    s=one(s,"if(depthProtectionReady_&&depthApplied&&temporalHudReady&&",
          """// The new extra pass is optional under a measured GPU cost guard.
                // Never drop the V7 baseline or skip native Warp itself.
                const bool depthBudget=jf::protectionMode!=4||costSeconds_<=.0018;
                if(depthProtectionReady_&&depthApplied&&temporalHudReady&&depthBudget&&""")
    s=one(s,"struct {UINT ww,wh,mw,mh;float gx,gy;} dc{workW_,workH_,maskW_,maskH_,p.historyX,p.historyY};",
          "struct {UINT ww,wh,mw,mh;float gx,gy,tx,ty,cx,cy;} dc{workW_,workH_,maskW_,maskH_,p.historyX,p.historyY,p.tanX,p.tanY,cameraX,cameraY};")
    return s
edit(root/"v130_protected_warp.h",compositor)

# Historical color remains independent of AI depth here: this render uses
# the existing speculative queue and must not wait for late depth output.
# For mode 4 do not alter a single pixel with any original V7 weight.
# Use previous-real color only for a strong boundary agreement, no
# historical expansion into protected regions.
def history(s):
    s=one(s,"if(reuseWeights==0||(priorHudValid&3u)!=3u||ws>.5)return base;",
          """if(reuseWeights==0||(priorHudValid&3u)!=3u||ws>.5)return base;
    const bool v7=(priorHudValid&4u)!=0;
    if(v7&&ws>.001)return base;""")
    s=one(s,"if(votes>=2)return previousColor.SampleLevel(samp,oldUV,0);",
          "if(votes>=(v7?3u:2u))return previousColor.SampleLevel(samp,oldUV,0);")
    return s
for n in ["warp-native-center.hlsl","warp-direct-cached.hlsl"]:edit(assets/n,history)
def extrap(s):
    for tag in ["JFCOMPUTE","JFDIRECT"]:
        a=s.index('R"'+tag+'(')+len('R"'+tag+'(');b=s.index(')'+tag+'";',a)
        s=s[:a]+history(s[a:b])+s[b:]
    # Mode 4 keeps flags 2,4,8 clear in the fused mask (V7 branch).
    s=one(s,"(jf::protectionMode>=2?4u:0u)","(jf::protectionMode>=2&&jf::protectionMode<=3?4u:0u)")
    return one(s,"priorHudValid?(1u|((reuseWeights&&jf::historicalReconstruction&&jf::adaptiveProtection)?2u:0u)):0u};",
          "priorHudValid?(1u|((reuseWeights&&jf::historicalReconstruction&&(jf::adaptiveProtection||jf::protectionMode==4))?2u:0u)|(jf::protectionMode==4?4u:0u)):0u};")
edit(root/"v117_extrapolation.h",extrap)
print("V13 V7 soft protection and exact base no-warp rule retained; optional additive valid depth, calibrated local rotation residual and tighter unprotected historical sampling.")
