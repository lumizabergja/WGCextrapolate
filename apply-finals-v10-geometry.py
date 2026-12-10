from pathlib import Path
import re
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V10 geometry anchor: "+a[:150]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
# Keep all three previous classifier branches, adding a fourth which uses
# V9 RGB evidence plus a conservative depth refinement at Warp time.
edit(root/"v117_extrapolation.h",lambda s:one(s,"(jf::protectionMode==2?4u:0u)","(jf::protectionMode>=2?4u:0u)"))
edit(root/"jf_original.h",lambda s:one(s,"inline unsigned protectionMode=2;","inline unsigned protectionMode=3;"))
edit(root/"main.cpp",lambda s:one(s,'jf::protectionMode=std::min<UINT>(2,GetPrivateProfileIntW(L"LateWarp",L"adaptive_native_protection",2,mouseIni.c_str()));',
    'jf::protectionMode=std::min<UINT>(3,GetPrivateProfileIntW(L"LateWarp",L"adaptive_native_protection",3,mouseIni.c_str()));'))
edit(Path("fg/FrameWarp.ini"),lambda s:one(s,"; 0 = V7 original, 1 = V8 adaptive, 2 = V9 RGB adaptive. Restart FG after changing.\nadaptive_native_protection=2",
    "; 0 = V7, 1 = V8, 2 = V9 RGB, 3 = V10 depth-assisted Warp. Restart FG after changing.\nadaptive_native_protection=3"))

# Explicit validity image distinguishes accepted AI depth from the
# original fallback proxy. Every dispatched pixel is initialized.
def depth(s):
    s=one(s,"Ptr<ID3D12Resource> input_;","Ptr<ID3D12Resource> input_,validity_;\n    bool confidenceEnabled_=false;")
    s=one(s,"range.NumDescriptors=1;range.BaseShaderRegister=0;","range.NumDescriptors=prep?1:2;range.BaseShaderRegister=0;")
    s=one(s,"RWTexture2D<float> depth:register(u0);","RWTexture2D<float> depth:register(u0);\nRWTexture2D<float> validity:register(u1);")
    s=one(s," if(id.x>=dw||id.y>=dh)return;\n float2 uv="," if(id.x>=dw||id.y>=dh)return;\n if(pad>.5)validity[id.xy]=0.;\n float2 uv=")
    s=one(s," depth[id.xy]=saturate(z-.1*z/m);"," depth[id.xy]=saturate(z-.1*z/m);\n if(pad>.5)validity[id.xy]=1.;")
    s=one(s,"const std::filesystem::path& dir,UINT){","const std::filesystem::path& dir,UINT,bool confidenceEnabled=false){")
    s=one(s,"dev_=d;auto dd=depth->GetDesc();dw_=UINT(dd.Width);dh_=dd.Height;",
        """dev_=d;auto dd=depth->GetDesc();dw_=UINT(dd.Width);dh_=dd.Height;
        confidenceEnabled_=confidenceEnabled;
        D3D12_HEAP_PROPERTIES vh{};vh.Type=D3D12_HEAP_TYPE_DEFAULT;vh.CreationNodeMask=vh.VisibleNodeMask=1;
        dd.Format=DXGI_FORMAT_R32_FLOAT;dd.Flags=D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS;
        Check(d->CreateCommittedResource(&vh,D3D12_HEAP_FLAG_NONE,&dd,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,nullptr,IID_PPV_ARGS(&validity_)),"depth validity");""")
    s=one(s,"hd.NumDescriptors=2;hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;","hd.NumDescriptors=3;hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;")
    s=one(s,"d->CreateUnorderedAccessView(depth,nullptr,&uv,Cpu(1));","d->CreateUnorderedAccessView(depth,nullptr,&uv,Cpu(1));\n        d->CreateUnorderedAccessView(validity_.Get(),nullptr,&uv,Cpu(2));")
    s=one(s,"    bool Active()const","    ID3D12Resource* Validity()const{return validity_.Get();}\n    bool Active()const")
    s=one(s,"Transition(l,b.data.Get(),ua,ns);Transition(l,depth,ns,ua);",
          "Transition(l,b.data.Get(),ua,ns);Transition(l,depth,ns,ua);Transition(l,validity_.Get(),ns,ua);")
    s=one(s,"yaw,pitch,.25f,0.f};","yaw,pitch,.25f,confidenceEnabled_?1.f:0.f};")
    s=one(s,"Transition(l,depth,ua,ns);Transition(l,b.data.Get(),ns,ua);",
          "Transition(l,validity_.Get(),ua,ns);Transition(l,depth,ua,ns);Transition(l,b.data.Get(),ns,ua);")
    return s
edit(root/"jf_ai_depth.h",depth)
h=(root/"jf_ai_depth.h").read_text(encoding="utf-8")
for name,body in re.findall(r'char (prepShader|postShader)\[\]=R"HLSL\((.*?)\)HLSL";',h,re.S):
    (assets/("v6-"+name+".hlsl")).write_text(body,encoding="utf-8")

# A depth-only prior cannot identify a weapon. Require near, coherent AI
# geometry AND a slow image vector relative to camera motion. Retain all
# V9 protected pixels and never promote an invalid/fallback depth pixel.
shader=r"""
Texture2D<float2> mv:register(t0);
Texture2D<float> hud:register(t1);
Texture2D<float> depth:register(t2);
Texture2D<float> valid:register(t3);
RWTexture2D<float> mask:register(u0);
cbuffer C:register(b0){uint ww,wh,mw,mh;float gx,gy;};
float Metric(int2 p){
 float z=depth.Load(int3(p,0));
 return .1*(1000./999.9)/max(1000./999.9-z,1.e-5);
}
[numthreads(8,8,1)]void CSMain(uint3 id:SV_DispatchThreadID){
 if(id.x>=mw||id.y>=mh)return;
 int2 last=int2(ww-1,wh-1);
 int2 p=clamp(int2((float2(id.xy)+.5)*float2(ww,wh)/float2(mw,mh)),0,last);
 if(hud.Load(int3(p,0))>=165.5/255.){mask[id.xy]=1.;return;}
 float2 g=float2(gx,gy),v=mv.Load(int3(p,0));
 float n=length(g);
 if(n<2.||!all(isfinite(v))||length(v)>max(.65,.18*n)||valid.Load(int3(p,0))<.5){mask[id.xy]=0.;return;}
 float z=Metric(p);
 if(!isfinite(z)||z<.1||z>1.2){mask[id.xy]=0.;return;}
 const int2 off[4]={int2(-1,0),int2(1,0),int2(0,-1),int2(0,1)};
 uint agree=0;
 [unroll]for(int k=0;k<4;++k){
   int2 q=clamp(p+off[k],0,last);
   if(valid.Load(int3(q,0))>.5&&abs(Metric(q)-z)<=max(.1,.2*z))++agree;
 }
 mask[id.xy]=agree>=3?1.:0.;
}
"""
(assets/"v10-depth-protection.hlsl").write_text(shader,encoding="utf-8")
(root/"jf_v10_protection.h").write_text('#pragma once\nnamespace jf {\ninline constexpr char depthProtection[]=R"V10MASK('+shader+')V10MASK";\n}\n',encoding="utf-8")
def helper(s):
    s=one(s,"ID3D12Resource* src2=nullptr){","ID3D12Resource* src2=nullptr,ID3D12Resource* src3=nullptr,ID3D12Resource* src4=nullptr){")
    s=one(s,"if(srvs_==2){Srv(d,src2,h);h.ptr+=stride_;}Uav(d,dst,h);",
          "if(srvs_>=2){Srv(d,src2,h);h.ptr+=stride_;}if(srvs_>=3){Srv(d,src3,h);h.ptr+=stride_;}if(srvs_>=4){Srv(d,src4,h);h.ptr+=stride_;}Uav(d,dst,h);")
    return s
edit(root/"jf_original.h",helper)

# Motion vectors supplied to Warp now respect the same protected
# screen-space regions in V10. Do not subtract estimated camera motion
# from NGX vectors: the native runtime expects full image motion.
def motion(s):
    s=one(s,"Texture2D<float2> mv:register(t0);","Texture2D<float2> mv:register(t0);\nTexture2D<float> holdMask:register(t1);")
    s=one(s,"float tx,ty,gx,gy,alpha;};","float tx,ty,gx,gy,alpha;uint mw,mh,mode;};")
    s=one(s," float2 v=Flow(int2(round(Anchor(float2(id.xy)))));",
        """ if(mode==3){
   int2 p=clamp(int2((float2(id.xy)+.5)*float2(mw,mh)/float2(ww,wh)),0,int2(mw-1,mh-1));
   if(holdMask.Load(int3(p,0))>.5){dst[id.xy]=0.;return;}
 }
 float2 v=Flow(int2(round(Anchor(float2(id.xy)))));""")
    return s
p=assets/"finals-motion.hlsl"
edit(p,motion)
def geom(s):
    a=s.index('R"FMOTION(')+len('R"FMOTION(');b=s.index(')FMOTION";',a)
    return s[:a]+motion(s[a:b])+s[b:]
edit(root/"jf_finals_geometry.h",geom)

def compositor(s):
    s=one(s,'#include "jf_ai_depth.h"','#include "jf_ai_depth.h"\n#include "jf_v10_protection.h"')
    s=one(s,"UltraMetricDepth aiDepth_;","UltraMetricDepth aiDepth_;jf::Compute depthProtection_;bool depthProtectionReady_=false;")
    s=one(s,"aiDepth_.Init(dev,w_,h_,native_.Depth(),directory,Ring);",
          "aiDepth_.Init(dev,w_,h_,native_.Depth(),directory,Ring,jf::protectionMode==3);")
    s=one(s,"finalsMotion_.Init(dev,jf::finalsMotion,7,2);","finalsMotion_.Init(dev,jf::finalsMotion,10,2,2);")
    s=one(s,"            finalsMotion_.Bind(dev,i,i?flow1:flow0,native_.Motion());","")
    s=one(s,"maskPass_.Init(dev,jf::nowarpShader,7,2,2);",
          """maskPass_.Init(dev,jf::nowarpShader,7,2,2);
        depthProtectionReady_=jf::protectionMode==3&&aiDepth_.Active()&&aiDepth_.Validity();
        if(depthProtectionReady_)depthProtection_.Init(dev,jf::depthProtection,6,2,4);""")
    s=one(s,"maskPass_.Bind(dev,i,i?flow1:flow0,mask_[i].Get(),i?hud1:hud0);",
          """maskPass_.Bind(dev,i,i?flow1:flow0,mask_[i].Get(),i?hud1:hud0);
            finalsMotion_.Bind(dev,i,i?flow1:flow0,native_.Motion(),mask_[i].Get());
            if(depthProtectionReady_)depthProtection_.Bind(dev,i,i?flow1:flow0,mask_[i].Get(),i?hud1:hud0,native_.Depth(),aiDepth_.Validity());""")
    # Mode 3 must not keep an augmented mask if its depth expires.
    s=one(s,"if(maskGeneration_[flowIndex]!=maskGeneration||maskGeneration==0||maskHudValid_[flowIndex]!=temporalHudReady){",
          "if(jf::protectionMode==3||maskGeneration_[flowIndex]!=maskGeneration||maskGeneration==0||maskHudValid_[flowIndex]!=temporalHudReady){")
    s=one(s,"struct {UINT w,h;float tx,ty,gx,gy,alpha;} geo{",
          "struct {UINT w,h;float tx,ty,gx,gy,alpha;UINT mw,mh,mode;} geo{")
    s=one(s,"workW_,workH_,p.tanX,p.tanY,p.historyX,p.historyY,cacheIsReal_?0.f:alpha};",
          "workW_,workH_,p.tanX,p.tanY,p.historyX,p.historyY,cacheIsReal_?0.f:alpha,maskW_,maskH_,jf::protectionMode};")
    s=one(s,"static_assert(sizeof(geo)==7*sizeof(float));","static_assert(sizeof(geo)==10*sizeof(float));")
    s=one(s,"aiDepth_.Apply(l,slot,native_.Depth(),captureTime,anchorX,anchorY,p.tanX,p.tanY,signal);",
          """const bool depthApplied=aiDepth_.Apply(l,slot,native_.Depth(),captureTime,anchorX,anchorY,p.tanX,p.tanY,signal);
                // For synthetic sources require small embedded displacement:
                // the retained real-pair HUD map and the generated depth may
                // otherwise describe different image coordinates.
                if(depthProtectionReady_&&depthApplied&&temporalHudReady&&
                   (cacheIsReal_||(alpha<=.25f&&std::hypot(embeddedX,embeddedY)<=2.f))){
                    struct {UINT ww,wh,mw,mh;float gx,gy;} dc{workW_,workH_,maskW_,maskH_,p.historyX,p.historyY};
                    Barrier(l,mask,npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                    depthProtection_.Run(l,geoIndex,&dc,maskW_,maskH_);
                    Barrier(l,mask,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
                }""")
    return s
edit(root/"v130_protected_warp.h",compositor)

# Supply a calibrated estimate of backward camera displacement for the
# same real pair, not the latest unrelated mouse delta. Keep full OFA
# for color and NGX, with the median fallback on rejected calibration.
def main(s):
    a="                    V130ProtectedWarp::Params wp{"
    b=r"""                    float geoCamX=jfFlow>=0?jfMedianX[jfFlow]:0.f;
                    float geoCamY=jfFlow>=0?jfMedianY[jfFlow]:0.f;
                    if(jf::protectionMode==3&&jfFlow>=0&&jfT1[jfFlow]==latestTime){
                        float cx=0.f,cy=0.f;
                        if(MousePairMotion(jfT0[jfFlow],jfT1[jfFlow],cx,cy)){
                            const auto pair=jf::EmbeddedCamera(1.f,
                                geoCamX*float(d.width)/d.sourceWidth,
                                geoCamY*float(d.height)/d.sourceHeight,true,cx,cy);
                            geoCamX=pair.x*float(d.sourceWidth)/d.width;
                            geoCamY=pair.y*float(d.sourceHeight)/d.height;
                        }
                    }
                    V130ProtectedWarp::Params wp{"""
    s=one(s,a,b)
    return one(s,"jfFlow>=0?jfMedianX[jfFlow]:0.f,jfFlow>=0?jfMedianY[jfFlow]:0.f,","geoCamX,geoCamY,")
edit(root/"main.cpp",main)
print("V10 fourth optional protection mode, validity-aware near foreground refinement on matching context, protected Warp vectors and calibrated pair camera reference.")
