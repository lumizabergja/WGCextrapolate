from pathlib import Path
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V11 history anchor: "+a[:150]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Reuse the existing two native real-color textures and matching
# per-pair confidence images. No new frame queue, texture or CPU copy.
# Only inspect historical color at rejected prediction footprints.
history=r'''
bool InsideHistory(float2 uv){
    const float2 low=.5/float2(w,h);
    return all(uv>=low)&&all(uv<=1.-low);
}
int2 HistoryPixel(float2 uv){
    return clamp(int2(uv*float2(w,h)),0,int2(w-1,h-1));
}
float ColorError(float3 a,float3 b){
    float3 d=abs(a-b);return max(d.x,max(d.y,d.z));
}
bool FootprintProtected(float2 uv,bool previous){
    int2 a=int2(floor(uv*float2(w,h)-.5));
    int2 last=int2(w-1,h-1);
    const int2 off[4]={int2(0,0),int2(1,0),int2(0,1),int2(1,1)};
    [unroll]for(int k=0;k<4;++k){
        int2 p=clamp(a+off[k],0,last);
        float v=previous?previousHud.Load(int3(p,0)):cachedWeight.Load(int3(p,0));
        if(v>=.65)return true;
    }
    return false;
}
float4 ReconstructHistory(float2 uv,float2 suv,float2 duv,float4 base,float ws){
    // bit 0: valid immediately preceding real pair. bit 1: enabled.
    // Cached-only: no SRV access while the weight UAV is being written.
    if(reuseWeights==0||(priorHudValid&3u)!=3u||ws>.5)return base;
    const float2 size=float2(w,h);
    if(!all(isfinite(suv))||!all(isfinite(duv)))return src.Load(int3(HistoryPixel(uv),0));
    bool inside=InsideHistory(suv);
    bool blocked=false;
    if(inside)blocked=FootprintProtected(suv,false);
    float2 sourceFlow=mv.SampleLevel(samp,saturate(suv),0)/float2(ww,wh);
    float motionError=length((sourceFlow-duv)*size);
    // Cheap exit for a clean, coherent current-frame footprint.
    if(inside&&!blocked&&motionError<=max(1.5,.18*length(duv*size)))return base;

    // Only use old color when backward flow maps the proposed surface
    // to an in-bounds, unprotected footprint in the preceding real image.
    float2 oldUV=suv+duv;
    if(!InsideHistory(oldUV)||FootprintProtected(oldUV,true))
        return blocked?src.Load(int3(HistoryPixel(uv),0)):base;

    // Validate nearby visible samples on the same motion surface.
    // Require two agreeing probes, no cross-foreground RGB comparisons.
    const float2 off[4]={float2(-2,0),float2(2,0),float2(0,-2),float2(0,2)};
    uint votes=0;
    [unroll]for(int k=0;k<4;++k){
        float2 q=suv+off[k]/size,oq=q+duv;
        if(!InsideHistory(q)||!InsideHistory(oq))continue;
        if(FootprintProtected(q,false)||FootprintProtected(oq,true))continue;
        float2 qv=mv.SampleLevel(samp,q,0)/float2(ww,wh);
        if(length((qv-duv)*size)>max(1.,.12*length(duv*size)))continue;
        float3 c=src.SampleLevel(samp,q,0).rgb;
        float3 old=previousColor.SampleLevel(samp,oq,0).rgb;
        if(ColorError(c,old)<=.045)++votes;
    }
    if(votes>=2)return previousColor.SampleLevel(samp,oldUV,0);
    // Do not pull known foreground/HUD color into the background.
    // A rejected edge uses the unwarped destination rather than a trail.
    return blocked?src.Load(int3(HistoryPixel(uv),0)):base;
}
'''
def warp(s,direct):
    if direct:
        s=one(s,"Texture2D<float> cachedWeight : register(t5);",
              "Texture2D<float> cachedWeight : register(t5);\nTexture2D<float> previousHud : register(t6);\nTexture2D<float4> previousColor : register(t7);")
        a=s.index("float4 PSDirect(")
        s=s[:a]+history+s[a:]
    else:
        s=one(s,"Texture2D<float> previousHud : register(t6);",
              "Texture2D<float> previousHud : register(t6);\nTexture2D<float4> previousColor : register(t7);")
        a=s.index("[numthreads(8, 8, 1)]")
        s=s[:a]+history+s[a:]
    # Run after the original confidence is known; the existing native
    # center/rect and stationary-pixel restoration still takes priority.
    return one(s,"    [branch] if (ws > 0.001)",
        "    [branch] if ((priorHudValid&3u)==3u && reuseWeights!=0 && ws<=.5)\n        c=ReconstructHistory(uv,suv,duv,c,ws);\n    [branch] if (ws > 0.001)")
for name,direct in [("warp-native-center.hlsl",False),("warp-direct-cached.hlsl",True)]:
    edit(assets/name,lambda s,d=direct:warp(s,d))
def extrap(s):
    for tag,direct in [("JFCOMPUTE",False),("JFDIRECT",True)]:
        a=s.index('R"'+tag+'(')+len('R"'+tag+'(')
        b=s.index(')'+tag+'";',a)
        s=s[:a]+warp(s[a:b],direct)+s[b:]
    s=one(s,"range.NumDescriptors=7;","range.NumDescriptors=8;")
    s=one(s,"warpRanges[1].OffsetInDescriptorsFromTableStart=7;",
          "warpRanges[1].OffsetInDescriptorsFromTableStart=8;")
    s=one(s,"hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*2*10;",
          "hd.NumDescriptors=2*DlssExperiment::kMaxInputSets*2*11;")
    s=one(s,"hnd.ptr+=((c*DlssExperiment::kMaxInputSets+s)*2+mode)*10*stride_;",
          "hnd.ptr+=((c*DlssExperiment::kMaxInputSets+s)*2+mode)*11*stride_;")
    s=one(s,"dev->CreateShaderResourceView(mode?nullptr:hud_[1-c].Get(),&sd,hnd);\n            hnd.ptr+=stride_;jf::Uav(dev,computed_.Get(),hnd);",
          """dev->CreateShaderResourceView(hud_[1-c].Get(),&sd,hnd);
            hnd.ptr+=stride_;jf::Srv(dev,color_[1-c].Get(),hnd);
            hnd.ptr+=stride_;jf::Uav(dev,computed_.Get(),hnd);""")
    s=one(s,"direct.ptr+=((color*DlssExperiment::kMaxInputSets+set)*2+1)*10*stride_;",
          "direct.ptr+=((color*DlssExperiment::kMaxInputSets+set)*2+1)*11*stride_;")
    s=one(s,"handle.ptr+=((color*DlssExperiment::kMaxInputSets+set)*2+(reuseWeights?1u:0u))*10*stride_;",
          "handle.ptr+=((color*DlssExperiment::kMaxInputSets+set)*2+(reuseWeights?1u:0u))*11*stride_;")
    # Do not add historical bit to the noncached confidence calculation.
    return one(s,"reuseWeights?1u:0u,priorHudValid?1u:0u};",
          "reuseWeights?1u:0u,priorHudValid?(1u|((reuseWeights&&jf::historicalReconstruction&&jf::adaptiveProtection)?2u:0u)):0u};")
edit(root/"v117_extrapolation.h",extrap)
edit(root/"jf_original.h",lambda s:one(s,"inline unsigned protectionMode=3;","inline unsigned protectionMode=3;\ninline bool historicalReconstruction=true;"))
edit(root/"main.cpp",lambda s:one(s,"    jf::adaptiveProtection=jf::protectionMode!=0;",
    '    jf::adaptiveProtection=jf::protectionMode!=0;\n    jf::historicalReconstruction=GetPrivateProfileIntW(L"LateWarp",L"historical_reconstruction",1,mouseIni.c_str())!=0;'))
edit(Path("fg/FrameWarp.ini"),lambda s:one(s,"adaptive_native_protection=3",
    "adaptive_native_protection=3\n; V11 validated two-real-frame reconstruction on motion boundaries. 0 = V10 extrapolation.\nhistorical_reconstruction=1"))

# Real-frame timing and source-pair identity remain those of V10. Do
# not feed an unverified color history into the native NGX private API.
print("V11 optional historical RGB reconstruction for rejected extrapolation footprints; existing real pair, confidence and GPU history fences; V10 native Warp retained.")
