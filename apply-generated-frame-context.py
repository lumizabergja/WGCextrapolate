from pathlib import Path
import hashlib
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("generated context anchor: "+a[:120]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Same sampling coordinate and hard rejection as Ghost Rejection's
# generated color shader. No extra source capture or synthetic OFA history.
# Native 1x1 output flow and gray images share the real anchor extent.
# Explicit bilinear loads reproduce the existing linear-clamp sampler.
common=r'''
Texture2D<float2> mv:register(t0);
Texture2D<float> cachedWeight:register(t1);
Texture2D<float> gcur:register(t2);
Texture2D<float> gprev:register(t3);
cbuffer C:register(b0){uint ww,wh;float tx,ty,yaw,pitch,gx,gy,alpha;};
float2 Flow(int2 p){return mv.Load(int3(clamp(p,int2(0,0),int2(ww-1,wh-1)),0));}
float GrayAt(Texture2D<float> img,float2 uv){
 uint w,h;img.GetDimensions(w,h);
 float2 q=uv*float2(w,h)-.5;
 int2 a=int2(floor(q)),last=int2(w-1,h-1);
 float2 f=frac(q);
 float x0=lerp(img.Load(int3(clamp(a,0,last),0)),img.Load(int3(clamp(a+int2(1,0),0,last),0)),f.x);
 float x1=lerp(img.Load(int3(clamp(a+int2(0,1),0,last),0)),img.Load(int3(clamp(a+1,0,last),0)),f.x);
 return lerp(x0,x1,f.y);
}
float2 FlowAt(float2 uv){
 float2 q=uv*float2(ww,wh)-.5;
 int2 a=int2(floor(q));float2 f=frac(q);
 return lerp(lerp(Flow(a),Flow(a+int2(1,0)),f.x),lerp(Flow(a+int2(0,1)),Flow(a+1),f.x),f.y);
}
bool Context(int2 p,out float2 sourceUV,out float2 v){
 float2 size=float2(ww,wh),low=.5/size;
 float2 uv=(float2(p)+.5)/size;
 sourceUV=uv;
 v=Flow(p);
 if(cachedWeight.Load(int3(p,0))>.5){v=0;return false;}
 // Real image: use the matching original source coordinates.
 if(alpha<=0.)return true;
 float2 q=uv+v*alpha/size;
 if(any(q<low)||any(q>1-low)){v=0;return false;}
 int2 a=int2(floor(q*size-.5)),last=int2(ww-1,wh-1);
 const float tolerance=max(1.5,.30*length(v));
 [unroll] for(int y=0;y<2;++y){
  [unroll] for(int x=0;x<2;++x){
   int2 k=clamp(a+int2(x,y),0,last);
   if(cachedWeight.Load(int3(k,0))>.5||length(Flow(k)-v)>tolerance){v=0;return false;}
  }
 }
 float2 sv=FlowAt(q);
 float2 back=q+sv/size;
 if(any(back<low)||any(back>1-low)){v=0;return false;}
 if(abs(GrayAt(gcur,q)-GrayAt(gprev,back))>.12){v=0;return false;}
 sourceUV=q;v=sv;return true;
}
float2 Rot(float2 uv){
 float sy,cy,sp,cp;sincos(yaw,sy,cy);sincos(pitch,sp,cp);
 float3 r=float3((uv.x*2-1)*tx,(1-uv.y*2)*ty,1);
 float3 q=float3(cy*r.x+sy*sp*r.y+sy*cp*r.z,cp*r.y-sp*r.z,-sy*r.x+cy*sp*r.y+cy*cp*r.z);
 return (.5+float2(q.x/tx,-q.y/ty)*(.5/max(q.z,.01))-uv)*float2(ww,wh);
}
'''
depth=common+r'''
RWTexture2D<float> dst:register(u0);
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=ww||id.y>=wh)return;
 float2 uv,v;float z=1000.;
 if(Context(int2(id.xy),uv,v)){
  float2 g=float2(gx,gy)-Rot(float2(.5,.5));
  float2 residual=v-Rot(uv);
  float baseline=length(g),d=dot(residual,g)/max(baseline,.001);
  float perp=length(residual-g*d/max(baseline,.001));
  if(baseline>=1.5 && d>=.5 && perp<=max(.75,.35*d))
    z=clamp(4.*baseline/d,.2,100.);
 }
 const float q=1000./999.9;
 dst[id.xy]=saturate(q-.1*q/z);
}
'''
motion=common+r'''
RWTexture2D<float2> dst:register(u0);
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=ww||id.y>=wh)return;
 float2 uv,v;
 // Preserve the existing experimental NGX backward-flow convention.
 // This is a spatially advected velocity over the real-frame interval,
 // not a measured engine motion vector or an assumed per-present ABI.
 dst[id.xy]=Context(int2(id.xy),uv,v)?v:float2(0,0);
}
'''
mask=common+r'''
RWTexture2D<float> dst:register(u0);
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=ww||id.y>=wh)return;
 float2 uv,v;
 dst[id.xy]=Context(int2(id.xy),uv,v)?0.:1.;
}
'''
for name,code in [("geometric-depth",depth),("geometric-motion",motion),("nowarp",mask)]:
    (assets/(name+".hlsl")).write_text(code,encoding="utf-8")
(root/"jf_geometric_depth.h").write_text('#pragma once\nnamespace jf {\ninline constexpr char geoDepth[]=R"GDEPTH('+depth+')GDEPTH";\ninline constexpr char geoMotion[]=R"GMOTION('+motion+')GMOTION";\n}\n',encoding="utf-8")

def helpers(s):
    a=s.index('inline constexpr char nowarpShader[]=R"JFHLSL(')+len('inline constexpr char nowarpShader[]=R"JFHLSL(')
    b=s.index(')JFHLSL";',a)
    s=s[:a]+mask+s[b:]
    s=one(s,"ID3D12Resource* dst,ID3D12Resource* src2=nullptr){","ID3D12Resource* dst,ID3D12Resource* src2=nullptr,ID3D12Resource* src3=nullptr,ID3D12Resource* src4=nullptr){")
    s=one(s,"if(srvs_==2){Srv(d,src2,h);h.ptr+=stride_;}Uav(d,dst,h);","if(srvs_>=2){Srv(d,src2,h);h.ptr+=stride_;}if(srvs_>=3){Srv(d,src3,h);h.ptr+=stride_;}if(srvs_>=4){Srv(d,src4,h);h.ptr+=stride_;}Uav(d,dst,h);")
    return s
edit("jf_original.h",helpers)

# Do not touch either generated-color shader. Only expose existing gray
# resources, which remain protected by the producer/consumer fences.
edit("v117_extrapolation.h",lambda s:one(s,"ID3D12Resource* Protection(UINT i)const{return weight_[i].Get();}","ID3D12Resource* Protection(UINT i)const{return weight_[i].Get();}\n    ID3D12Resource* Gray(UINT i)const{return gray_[i].Get();}"))

def main(s):
    s=one(s,"d.extrapolator.Protection(0),d.extrapolator.Protection(1));","d.extrapolator.Protection(0),d.extrapolator.Protection(1),d.extrapolator.Gray(0),d.extrapolator.Gray(1));")
    # The same accepted prediction fraction is used for mouse residual,
    # motion/depth/protection, and color. Cached real image uses alpha zero.
    s=one(s,"depthAlpha=std::clamp(float(v130CacheAlpha),0.f,1.f);","depthAlpha=real?0.f:std::max(0.f,float(v130CacheAlpha));")
    s=one(s,"if(doWarp && jfFlow>=0)historyReadDone[jfFlow]=warpDone;","if(doWarp && jfFlow>=0){historyReadDone[jfFlow]=warpDone;historyReadDone[1-jfFlow]=warpDone;}")
    s=one(s,"V1 shared 0-10% motion mask; optional native NGX Frame Warp.","V1 Ghost Rejection; per-prediction motion, relative depth and protection context; optional native NGX Frame Warp.")
    return s
edit("main.cpp",main)

def compositor(s):
    s=one(s,"ID3D12Resource* hud0,ID3D12Resource* hud1) {","ID3D12Resource* hud0,ID3D12Resource* hud1,ID3D12Resource* gray0,ID3D12Resource* gray1) {")
    s=one(s,"maskW_=w_;maskH_=h_; // full-output-resolution no-warp mask","maskW_=workW_;maskH_=workH_; // native flow extent")
    s=one(s,"geoDepthPass_.Init(dev,jf::geoDepth,9,2);","geoDepthPass_.Init(dev,jf::geoDepth,9,2,4);")
    s=one(s,"geoMotionPass_.Init(dev,jf::geoMotion,9,2);","geoMotionPass_.Init(dev,jf::geoMotion,9,2,4);")
    s=one(s,"geoDepthPass_.Bind(dev,i,i?flow1:flow0,native_.Depth());","geoDepthPass_.Bind(dev,i,i?flow1:flow0,native_.Depth(),i?hud1:hud0,i?gray1:gray0,i?gray0:gray1);")
    s=one(s,"geoMotionPass_.Bind(dev,i,i?flow1:flow0,native_.Motion());","geoMotionPass_.Bind(dev,i,i?flow1:flow0,native_.Motion(),i?hud1:hud0,i?gray1:gray0,i?gray0:gray1);")
    s=one(s,"maskPass_.Init(dev,jf::nowarpShader,7,2,2);","maskPass_.Init(dev,jf::nowarpShader,9,2,4);")
    s=one(s,"maskPass_.Bind(dev,i,i?flow1:flow0,mask_[i].Get(),i?hud1:hud0);","maskPass_.Bind(dev,i,i?flow1:flow0,mask_[i].Get(),i?hud1:hud0,i?gray1:gray0,i?gray0:gray1);")
    # Select matching generation but defer all mask work until the
    # actual accepted source pose/fraction is known. This also removes
    # mask GPU work entirely when native Frame Warp is OFF.
    a=s.index("            if(p.historyValid>0.5f){")
    b=s.index("            float priorYaw=0,priorPitch=0,depthAlpha=0;",a)
    s=s[:a]+'''            if(jf::nativeFrameWarp && p.historyValid>0.5f && temporalHudReady){
                mask=mask_[UINT(p.keyR)].Get();
            }
'''+s[b:]
    s=one(s,"            latch(p,priorYaw,priorPitch,depthAlpha);","            latch(p,priorYaw,priorPitch,depthAlpha);\n            if(cacheIsReal_)depthAlpha=0.f;")
    s=one(s,"                static_assert(sizeof(geo)==9*sizeof(float));","""                static_assert(sizeof(geo)==9*sizeof(float));
                // Each selected image gets its own full-resolution R8
                // protection, depth and motion. No stale pair-only mask.
                Barrier(l,mask,Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                maskPass_.Run(l,geoSlot,&geo,maskW_,maskH_);
                Barrier(l,mask,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);""")
    s=one(s,"            if(mask)Barrier(l,mask,npsr,Read);","            if(nativeMove)Barrier(l,mask,npsr,Read);")
    # A rejected prediction already contains the exact held real pixel.
    # Restore from the unwarped selected input instead of a potentially
    # different captured texture/coordinate.
    s=one(s,"    [branch] if(MaskAt(p)>.5)return realNow.Load(int3(p,0));","    [branch] if(MaskAt(p)>.5)return base;")
    return s
edit("v130_protected_warp.h",compositor)
print("Per-selected-image full-resolution protection, advected backward velocity, relative depth and Ghost Rejection aligned source mapping; no color shader changes; no Frame Warp compute while OFF.")
