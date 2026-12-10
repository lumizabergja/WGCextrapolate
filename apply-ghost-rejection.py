from pathlib import Path
import re
root=Path("fg/source")
assets=Path("fg/justflow-original")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("ghost rejection anchor: "+a[:120]+" count="+str(s.count(a)))
    return s.replace(a,b,1)

# Single-source output selection: never blend shifted/unshifted colors.
# Validate the actual source footprint against the already-computed binary
# map and reject samples crossing a large motion discontinuity or mismatched
# temporal luminance. Prior grayscale is used only for validation, not color.
helper=r'''
bool RejectWarpSample(float2 uv,float2 q,float2 v)
{
    const float2 size=float2(w,h);
    const float2 low=.5/size;
    if(any(q<low)||any(q>1-low))return true;
    if(reuseWeights==0)return true;
    int2 last=int2(w-1,h-1);
    int2 p=clamp(int2(uv*size),int2(0,0),last);
    if(cachedWeight.Load(int3(p,0))>.5)return true;
    int2 a=int2(floor(q*size-.5));
    const float2 d=v*float2(ww,wh);
    const float tolerance=max(1.5,.30*length(d));
    [unroll] for(int y=0;y<2;++y){
        [unroll] for(int x=0;x<2;++x){
            int2 k=clamp(a+int2(x,y),int2(0,0),last);
            if(cachedWeight.Load(int3(k,0))>.5)return true;
            float2 sv=mv.Load(int3(k,0));
            if(length(sv-d)>tolerance)return true;
        }
    }
    float2 back=q+mv.SampleLevel(samp,q,0)/float2(ww,wh);
    if(any(back<low)||any(back>1-low))return true;
    float ec=abs(gcur.SampleLevel(samp,q,0)-gprev.SampleLevel(samp,back,0));
    return ec>.12;
}
'''
def shader(s,direct):
    a="float4 PSDirect(" if direct else "[numthreads(8, 8, 1)]"
    i=s.index(a)
    s=s[:i]+helper+s[i:]
    s=one(s,"float4 c = src.SampleLevel(samp, saturate(suv), 0);","float4 c = src[id.xy];\n    [branch] if(!RejectWarpSample(uv,suv,duv)) c=src.SampleLevel(samp,suv,0);")
    s,n=re.subn(r'\[branch\]\s*if\s*\(ws\s*>\s*0\.001\)\s*c\s*=\s*lerp\(c,\s*src\.SampleLevel\(samp,\s*uv,\s*0\),\s*ws\);','[branch] if(ws>.5)c=src[id.xy];',s)
    if n!=1: raise RuntimeError("Expected one legacy blend: "+str(n))
    return s
p=root/"v117_extrapolation.h"
s=p.read_text(encoding="utf-8")
for d,direct in [("JFCOMPUTE",False),("JFDIRECT",True)]:
    a=s.index('R"'+d+'(')+len('R"'+d+'(')
    b=s.index(')'+d+'";',a)
    code=shader(s[a:b],direct)
    s=s[:a]+code+s[b:]
p.write_text(s,encoding="utf-8")
for name,direct in [("warp-native-center.hlsl",False),("warp-direct-cached.hlsl",True)]:
    p=assets/name
    p.write_text(shader(p.read_text(encoding="utf-8"),direct),encoding="utf-8")
print("Hard real-pixel fallback, protected source footprint checks, motion discontinuity and temporal luma rejection. Frame Warp remains optional; no additional frame or semantic mask.")
