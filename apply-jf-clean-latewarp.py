from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"clean latewarp anchor mismatch: "+a[:150]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Native output pixels, not a 4x4 block mask. Motion is still measured at
# the existing dense work resolution. The normalized coordinate mapping
# also handles a stretched output without treating source pixels as output.
shader=r'''
Texture2D<float2> mv:register(t0);
Texture2D<float> hud:register(t1);
RWTexture2D<float> dst:register(u0);
cbuffer C:register(b0){uint ww,wh,mw,mh;float gx,gy;uint hudValid;};
[numthreads(8,8,1)]
void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=mw||id.y>=mh)return;
 const int2 limit=int2(ww-1,wh-1);
 const int2 p=clamp(int2((float2(id.xy)+.5)*float2(ww,wh)/float2(mw,mh)),int2(0,0),limit);
 const float2 g=float2(gx,gy);
 const float gg=dot(g,g);
 // Preserve the original camera-relative rule, without promoting a
 // single stationary vector to an entire coarse tile plus neighbors.
 float hold=0;
 [branch] if(gg>1 && dot(mv.Load(int3(p,0)),g)<.5*gg)hold=1;
 // Exact temporal HUD confidence. A one-pixel cardinal extension only
 // for near-certain HUD edges avoids clipping the thinnest crosshairs.
 [branch] if(hudValid!=0 && hold==0){
   const float c=hud.Load(int3(p,0));
   if(c>=.65)hold=1;
   else if(c>=.30){
     float n=0;
     n=max(n,hud.Load(int3(clamp(p+int2(-1,0),int2(0,0),limit),0)));
     n=max(n,hud.Load(int3(clamp(p+int2(1,0),int2(0,0),limit),0)));
     n=max(n,hud.Load(int3(clamp(p+int2(0,-1),int2(0,0),limit),0)));
     n=max(n,hud.Load(int3(clamp(p+int2(0,1),int2(0,0),limit),0)));
     if(n>=.95)hold=1;
   }
 }
 dst[id.xy]=hold;
}
'''
def helper(s):
    a=s.index('inline constexpr char nowarpShader[]=R"JFHLSL(')+len('inline constexpr char nowarpShader[]=R"JFHLSL(')
    b=s.index(')JFHLSL";',a)
    return s[:a]+shader+s[b:]
edit("jf_original.h",helper)
Path("fg/justflow-original/nowarp.hlsl").write_text(shader,encoding="utf-8")
edit("v130_protected_warp.h",lambda s:sub(s,
    "maskW_=(workW_+3)/4;maskH_=(workH_+3)/4;",
    "maskW_=w_;maskH_=h_; // full-output-resolution no-warp mask"))

# Large external camera corrections are especially unreliable because
# LateWarp is supplied flat depth, not the actual game scene. Keep ordinary
# mouse motion unchanged; cap only the extreme residual. Zero disables cap.
(root/"jf_warp_bound.h").write_text(r'''#pragma once
#include <algorithm>
#include <cmath>
namespace jf {
inline bool BoundWarp(float& x,float& y,float outputHeight,float maxAt1080){
    if(!std::isfinite(x)||!std::isfinite(y)||!std::isfinite(outputHeight)||outputHeight<=0){x=y=0;return false;}
    if(maxAt1080>0){
        const float cap=maxAt1080*outputHeight/1080.f;
        const float length=std::hypot(x,y);
        if(!std::isfinite(length)){x=y=0;return false;}
        if(length>cap){const float k=cap/length;x*=k;y*=k;}
    }
    return std::abs(x)+std::abs(y)>=.25f;
}
}
''',encoding="utf-8")
def main(s):
    s='#include "jf_warp_bound.h"\n'+s
    s=sub(s,"    jf::LoadRects(mouseIni);",
      """    jf::LoadRects(mouseIni);
    const UINT maxWarpPixels=std::min<UINT>(256,GetPrivateProfileIntW(L"LateWarp",L"max_warp_pixels_at_1080",48,mouseIni.c_str()));""")
    s=sub(s,"const bool doWarp=learned && fabsf(sx)+fabsf(sy)>=.25f;",
      """const bool doWarp=learned && jf::BoundWarp(sx,sy,float(d.height),float(maxWarpPixels));""")
    return s
edit("main.cpp",main)
p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
s=sub(s,"[LateWarp]\n","[LateWarp]\n; Cap unusually large residual camera shifts to reduce RGB-only reprojection artifacts.\n; 48 pixels at 1080p, scaled by output height. 0 disables cap.\nmax_warp_pixels_at_1080=48\n")
p.write_text(s,encoding="utf-8")
Path("fg/tests/jf_warp_bound.cpp").write_text(r'''#include "../source/jf_warp_bound.h"
#include <cassert>
#include <limits>
int main(){
 float x=12,y=-5;assert(jf::BoundWarp(x,y,1080,48)&&x==12&&y==-5);
 x=60;y=80;assert(jf::BoundWarp(x,y,1080,48));assert(std::abs(std::hypot(x,y)-48)<.001f);
 x=60;y=80;assert(jf::BoundWarp(x,y,2160,48));assert(std::abs(std::hypot(x,y)-96)<.001f);
 x=60;y=80;assert(jf::BoundWarp(x,y,1080,0)&&x==60&&y==80);
 x=.1f;y=.1f;assert(!jf::BoundWarp(x,y,1080,48));
 x=std::numeric_limits<float>::infinity();y=1;assert(!jf::BoundWarp(x,y,1080,48)&&x==0&&y==0);
}
''',encoding="utf-8")
print("Full-resolution LateWarp mask and finite extreme-residual guard; JustFlow FG unchanged.")
