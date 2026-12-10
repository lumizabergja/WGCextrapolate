from pathlib import Path
import hashlib
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("Geometric depth anchor: "+a[:120])
    return s.replace(a,b,1)
keep=[root/n for n in ("v117_extrapolation.h","nvof_bridge.h","nvof_cuda_bridge.cpp","dlss_bridge.h")]
hashes={p:hashlib.sha256(p.read_bytes()).digest() for p in keep}
p=root/"justflow-native-latewarp.h"
s=p.read_text(encoding="utf-8")
s=one(s,"depth_=Texture(dw,dh,DXGI_FORMAT_R32_FLOAT,D3D12_RESOURCE_FLAG_NONE,","depth_=Texture(dw,dh,DXGI_FORMAT_R32_FLOAT,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,")
s=one(s,"motion_=Texture(dw,dh,DXGI_FORMAT_R16G16_FLOAT,D3D12_RESOURCE_FLAG_NONE,","motion_=Texture(dw,dh,DXGI_FORMAT_R16G16_FLOAT,D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS,")
s=one(s,"    ID3D12Resource* Output()const{return output_.Get();}","    ID3D12Resource* Output()const{return output_.Get();}\n    ID3D12Resource* Depth()const{return depth_.Get();}\n    ID3D12Resource* Motion()const{return motion_.Get();}")
p.write_text(s,encoding="utf-8")
assets=Path("fg/justflow-original")
depth=Path("geometric-depth.hlsl").read_text()
motion=Path("geometric-motion.hlsl").read_text()
for n,c in [("geometric-depth",depth),("geometric-motion",motion)]:
    (assets/(n+".hlsl")).write_text(c,encoding="utf-8")
(root/"jf_geometric_depth.h").write_text('#pragma once\nnamespace jf {\ninline constexpr char geoDepth[]=R"GDEPTH('+depth+')GDEPTH";\ninline constexpr char geoMotion[]=R"GMOTION('+motion+')GMOTION";\n}\n',encoding="utf-8")
p=root/"main.cpp"
s=p.read_text(encoding="utf-8")
s=one(s,"auto latchInput=[&](V130ProtectedWarp::Params& params){","auto latchInput=[&](V130ProtectedWarp::Params& params,float& priorYaw,float& priorPitch,float& depthAlpha){")
s=one(s,"                        params.dx=delta.x;params.dy=delta.y;",'''                        priorYaw=fresh?float(std::clamp(counts[0]*gMouseSensitivity*gMouseYawDegreesPerCount*rad,-.25,.25)):0.f;
                        priorPitch=fresh?float(std::clamp(counts[1]*gMouseSensitivity*gMousePitchDegreesPerCount*rad,-.25,.25)):0.f;
                        depthAlpha=std::clamp(float(v130CacheAlpha),0.f,1.f);
                        params.dx=delta.x;params.dy=delta.y;''')
s=one(s,"DirectLatency V1 native NGX Frame Warp trial: synthetic scene inputs; no custom warp fallback.","V1 native NGX geometric relative depth trial; no custom warp fallback.")
p.write_text(s,encoding="utf-8")
p=root/"v130_protected_warp.h"
s=p.read_text(encoding="utf-8")
s=one(s,'#include "jf_original.h"','#include "jf_original.h"\n#include "jf_geometric_depth.h"')
s=one(s,"JfNativeLatewarp native_;","JfNativeLatewarp native_;jf::Compute geoDepthPass_,geoMotionPass_;")
s=one(s,"native_.Init(dev,queue,w_,h_,workW_,workH_);",'''native_.Init(dev,queue,w_,h_,workW_,workH_);
        geoDepthPass_.Init(dev,jf::geoDepth,9,2);
        geoMotionPass_.Init(dev,jf::geoMotion,9,2);
        for(UINT i=0;i<2;++i){
            geoDepthPass_.Bind(dev,i,i?flow1:flow0,native_.Depth());
            geoMotionPass_.Bind(dev,i,i?flow1:flow0,native_.Motion());
        }''')
s=one(s,"            latch(p);\n            p.keyR=mask?(UINT(p.keyR)==index_?1.f:2.f):0.f;",'''            float priorYaw=0,priorPitch=0,depthAlpha=0;
            latch(p,priorYaw,priorPitch,depthAlpha);
            const UINT geoSlot=mask?UINT(p.keyR):0;
            // No matched optical flow: preserve the unwarped image.
            if(!mask || !(p.tanX>0 && p.tanY>0))p.dx=p.dy=0;
            p.keyR=mask?(UINT(p.keyR)==index_?1.f:2.f):0.f;''')
s=one(s,"            if(nativeMove){\n                Barrier(l,input,Read,npsr);",'''            if(nativeMove){
                // Real-anchor flow is sampled at the predicted source
                // location. Relative lateral parallax, not metric depth.
                struct {UINT ww,wh;float tx,ty,yaw,pitch,gx,gy,alpha;} geo{
                    workW_,workH_,p.tanX,p.tanY,priorYaw,priorPitch,p.historyX,p.historyY,depthAlpha};
                static_assert(sizeof(geo)==9*sizeof(float));
                Barrier(l,native_.Depth(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                geoDepthPass_.Run(l,geoSlot,&geo,workW_,workH_);
                Barrier(l,native_.Depth(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
                Barrier(l,native_.Motion(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                geoMotionPass_.Run(l,geoSlot,&geo,workW_,workH_);
                Barrier(l,native_.Motion(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
                Barrier(l,input,Read,npsr);''')
# Map screen pixels to actual mask texels, not full resolution coordinates.
s=one(s,"return flowIndex<1.5?maskCurrent.Load(int3(p,0)):maskOther.Load(int3(p,0));",'''uint mw,mh;maskCurrent.GetDimensions(mw,mh);
    int2 q=clamp(int2((float2(p)+.5)*pixel*float2(mw,mh)),int2(0,0),int2(mw-1,mh-1));
    return flowIndex<1.5?maskCurrent.Load(int3(q,0)):maskOther.Load(int3(q,0));''')
p.write_text(s,encoding="utf-8")
# Full-screen stationary protection. Compare motion magnitude to the
# median of eight surrounding samples. If the entire neighborhood is
# stationary, use the frame median as the reference instead.
# Do not add a fixed center area or a minimum pixel threshold.
for p in [root/"jf_original.h",assets/"nowarp.hlsl"]:
    s=p.read_text(encoding="utf-8")
    a=s.index(" // Preserve the original camera-relative rule")
    b=s.index(" dst[id.xy]=hold;",a)
    s=s[:a]+r''' // 10% relative-motion threshold across the entire screen.
 float samples[8];
 const int2 offsets[8]={int2(-24,0),int2(24,0),int2(0,-24),int2(0,24),
                       int2(-17,-17),int2(17,-17),int2(-17,17),int2(17,17)};
 [unroll] for(int k=0;k<8;++k)
   samples[k]=length(mv.Load(int3(clamp(p+offsets[k],int2(0,0),limit),0)));
 [unroll] for(int i=0;i<7;++i){
   [unroll] for(int j=i+1;j<8;++j){
      float lo=min(samples[i],samples[j]),hi=max(samples[i],samples[j]);
      samples[i]=lo;samples[j]=hi;
   }
 }
 const float local=.5*(samples[3]+samples[4]);
 const float reference=local>1.?local:sqrt(gg);
 const float speed=length(mv.Load(int3(p,0)));
 const float hold=(reference>1. && speed<=.10*reference)?1.:0.;
'''+s[b:]
    p.write_text(s,encoding="utf-8")
for p,d in hashes.items():
    assert hashlib.sha256(p.read_bytes()).digest()==d,"Changed V1 engine "+str(p)
print("Geometric depth and full-screen 10-percent relative-motion protection added. Relative scale and private NGX motion convention remain unvalidated.")
