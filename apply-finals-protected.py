from pathlib import Path
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("FINALS protected anchor: "+a[:140]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Keep the original 2x2 native extrapolator and the exact original protection
# classifier. Only the native final warp receives the new context.
pose=r'''#pragma once
#include <cmath>
namespace jf {
inline void FinalsView(float* m,float yaw,float pitch){
 const float cy=std::cos(yaw),sy=std::sin(yaw),cp=std::cos(pitch),sp=std::sin(pitch);
 const float v[16]={cy,sy*sp,sy*cp,0,0,cp,-sp,0,-sy,cy*sp,cy*cp,0,0,0,0,1};
 for(unsigned i=0;i<16;++i)m[i]=v[i];
}
inline void FinalsPose(float* source,float* target,float ay,float ap,float dy,float dp){
 float r[16];FinalsView(source,ay,ap);FinalsView(r,dy,dp);
 for(unsigned i=0;i<4;++i)for(unsigned j=0;j<4;++j){
  float v=0;for(unsigned k=0;k<4;++k)v+=source[i*4+k]*r[k*4+j];
  target[i*4+j]=v;
 }
}
}
'''
(root/"jf_finals_pose.h").write_text(pose,encoding="utf-8")
common=r'''
Texture2D<float2> mv:register(t0);
cbuffer C:register(b0){uint ww,wh;float tx,ty,gx,gy,alpha;};
float2 Flow(int2 p){return mv.Load(int3(clamp(p,int2(0,0),int2(ww-1,wh-1)),0));}
float2 Anchor(float2 p){
 float2 a=p;
 [unroll] for(int i=0;i<2;++i)a=p+max(alpha,0.)*Flow(int2(round(a)));
 return clamp(a,0,float2(ww-1,wh-1));
}
'''
motion=common+r'''
RWTexture2D<float2> dst:register(u0);
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=ww||id.y>=wh)return;
 float2 v=Flow(int2(round(Anchor(float2(id.xy)))));
 dst[id.xy]=all(isfinite(v))?clamp(v,-65504.,65504.):float2(0,0);
}
'''
depth=common+r'''
RWTexture2D<float> dst:register(u0);
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=ww||id.y>=wh)return;
 // Relative depth proxy only. Monocular flow cannot resolve true scene
 // depth or disentangle camera rotation and translation. Default to far
 // depth, and use a bounded parallax proxy only for coherent excess flow.
 float2 a=Anchor(float2(id.xy)),v=Flow(int2(round(a)));
 float2 g=float2(gx,gy);float n=length(g),z=1000.;
 float along=dot(v,g)/max(n,.001);
 float excess=along-n;
 float lateral=length(v-g*along/max(n,.001));
 if(all(isfinite(v))&&n>=2.&&excess>=max(1.,.3*n)&&lateral<=max(1.,.25*along))
    z=clamp(4.*n/excess,.5,100.);
 const float q=1000./999.9;
 dst[id.xy]=saturate(q-.1*q/z);
}
'''
for name,code in [("finals-motion",motion),("finals-depth",depth)]:
    (assets/(name+".hlsl")).write_text(code,encoding="utf-8")
(root/"jf_finals_geometry.h").write_text('#pragma once\nnamespace jf {\ninline constexpr char finalsMotion[]=R"FMOTION('+motion+')FMOTION";\ninline constexpr char finalsDepth[]=R"FDEPTH('+depth+')FDEPTH";\n}\n',encoding="utf-8")

def native(s):
    s=one(s,'#include "nvsdk_ngx.h"','#include "nvsdk_ngx.h"\n#include "jf_finals_pose.h"')
    s=one(s,"depth_=Texture(dw,dh,DXGI_FORMAT_R32_FLOAT,D3D12_RESOURCE_FLAG_NONE,","depth_=Texture(dw,dh,DXGI_FORMAT_R32_FLOAT,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,")
    s=one(s,"motion_=Texture(dw,dh,DXGI_FORMAT_R16G16_FLOAT,D3D12_RESOURCE_FLAG_NONE,","motion_=Texture(dw,dh,DXGI_FORMAT_R16G16_FLOAT,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,")
    s=one(s,"    ID3D12Resource* Output()const{return output_.Get();}","    ID3D12Resource* Output()const{return output_.Get();}\n    ID3D12Resource* Depth()const{return depth_.Get();}\n    ID3D12Resource* Motion()const{return motion_.Get();}")
    s=one(s,"float yaw,float pitch,float tx,float ty){","float yaw,float pitch,float tx,float ty,float anchorYaw=0.f,float anchorPitch=0.f){")
    s=one(s,"memcpy(proj_,projection,sizeof(projection));View(source_,0,0);View(target_,yaw,pitch);","memcpy(proj_,projection,sizeof(projection));jf::FinalsPose(source_,target_,anchorYaw,anchorPitch,yaw,pitch);")
    s=one(s,"if(!registered_||registeredColor_!=color||registeredMask_!=mask){eval(1);Uav(l,output_.Get());registered_=true;registeredColor_=color;registeredMask_=mask;}",
'''if(!registered_||registeredColor_!=color||registeredMask_!=mask){
            p->Set("Latewarp.WorldToViewMatrix",static_cast<void*>(source_));
            eval(1);Uav(l,output_.Get());registered_=true;registeredColor_=color;registeredMask_=mask;
        }
        p->Set("Latewarp.WorldToViewMatrix",static_cast<void*>(target_));''')
    return s
edit("justflow-native-latewarp.h",native)

def compositor(s):
    s=one(s,'#include "jf_original.h"','#include "jf_original.h"\n#include "jf_finals_geometry.h"')
    s=one(s,"JfNativeLatewarp native_;","JfNativeLatewarp native_;jf::Compute finalsDepth_,finalsMotion_;")
    s=one(s,"native_.Init(dev,queue,w_,h_,workW_,workH_);",'''native_.Init(dev,queue,w_,h_,workW_,workH_);
        finalsDepth_.Init(dev,jf::finalsDepth,7,2);
        finalsMotion_.Init(dev,jf::finalsMotion,7,2);
        for(UINT i=0;i<2;++i){
            finalsDepth_.Bind(dev,i,i?flow1:flow0,native_.Depth());
            finalsMotion_.Bind(dev,i,i?flow1:flow0,native_.Motion());
        }''')
    s=one(s,"UINT64 maskGeneration,bool temporalHudReady){","UINT64 maskGeneration,bool temporalHudReady,float anchorX=0.f,float anchorY=0.f,float alpha=0.f){")
    s=one(s,"            native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY);",'''            const UINT geoIndex=UINT(p.keyR);
            if(mask){
                struct {UINT w,h;float tx,ty,gx,gy,alpha;} geo{
                    workW_,workH_,p.tanX,p.tanY,p.historyX,p.historyY,cacheIsReal_?0.f:alpha};
                static_assert(sizeof(geo)==7*sizeof(float));
                Barrier(l,native_.Depth(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                finalsDepth_.Run(l,geoIndex,&geo,workW_,workH_);
                Barrier(l,native_.Depth(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
                Barrier(l,native_.Motion(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                finalsMotion_.Run(l,geoIndex,&geo,workW_,workH_);
                Barrier(l,native_.Motion(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
            }
            const float ay=cacheIsReal_?0.f:atanf(2.f*anchorX*p.tanX/float(w_));
            const float ap=cacheIsReal_?0.f:atanf(2.f*anchorY*p.tanY/float(h_));
            native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,ay,ap);''')
    # Keep the existing full-resolution camera-relative / temporal HUD
    # mask, exact protected-source restore and quality guard untouched.
    assert "if(MaskAt(p)>.5)return base;" in s
    return s
edit("v130_protected_warp.h",compositor)

def main(s):
    s=one(s,"const bool doWarp=learned && jf::BoundWarp(sx,sy,float(d.height),cap);",
          "const bool doWarp=learned && jfFlow>=0 && jf::BoundWarp(sx,sy,float(d.height),cap);")
    # The real-only path uses zero extrapolation horizon. Never issue an
    # unmasked native warp before a usable completed OFA pair exists.
    s=one(s,"d.v120HistoryFence->GetCompletedValue()>=motionReady[jfFlow]);",
          "d.v120HistoryFence->GetCompletedValue()>=motionReady[jfFlow],\n                        real?0.f:jfCacheResidualX,real?0.f:jfCacheResidualY,real?0.f:v130CacheAlpha);")
    return s
edit("main.cpp",main)
Path("fg/tests/jf_finals_pose.cpp").write_text(r'''#include "../source/jf_finals_pose.h"
#include "../source/v133_pacing.h"
#include <cassert>
#include <cmath>
int main(){
 float a[16],b[16],c[16];
 jf::FinalsPose(a,b,0,0,.15f,-.07f);jf::FinalsView(c,.15f,-.07f);
 for(int i=0;i<16;++i)assert(std::abs(b[i]-c[i])<1e-6f);
 jf::FinalsPose(a,b,.2f,.1f,0,0);
 for(int i=0;i<16;++i)assert(std::abs(a[i]-b[i])<1e-6f);
 jf::FinalsPose(a,b,.2f,0,.1f,0);jf::FinalsView(c,.3f,0);
 for(int i=0;i<16;++i)assert(std::abs(b[i]-c[i])<1e-6f);
 constexpr v133::PresentationMode off{1,true};
 static_assert(off.UsesMotionPresenter()&&!off.GeneratesFrames()&&!off.AllowsCachedWarp());
}
''',encoding="utf-8")
print("Native2 original protection retained; real-only and generated Frame Warp with estimated source/target pose and flow-driven context.")
