from pathlib import Path
import re

# Original NVOFA-based inverse gather, not Motion Forge source.
# Evaluate ten hypotheses (initial flow plus nine surrounding its predicted
# source), choose a consistent source; never blend two unrelated surfaces.
helper=r"""
float CandidateScore(float2 uv,float2 back,float2 extent,out float2 source){
    source=uv+back*t;
    float2 oldUV=source+back;
    if(any(source<0.0)||any(source>1.0)||any(oldUV<0.0)||any(oldUV>1.0))return 1e6;
    float2 local=mv.SampleLevel(samp,source,0)/extent;
    float2 err=(local-back)*extent;
    float match=abs(gcur.SampleLevel(samp,source,0)-gprev.SampleLevel(samp,oldUV,0));
    return length(err)*0.25+match*8.0;
}
float4 CandidateGather(float2 uv,float2 initial){
    float2 extent=float2(ww,wh);
    if(t<=0.0)return src.SampleLevel(samp,uv,0);
    float2 initialSource;
    float best=CandidateScore(uv,initial,extent,initialSource);
    float2 chosen=saturate(initialSource);
    // Evaluate a 3x3 support around the initial inverse estimate.
    float2 support=saturate(initialSource);
    [loop] for(int y=-1;y<=1;++y){
        [loop] for(int x=-1;x<=1;++x){
            float2 location=saturate(support+float2(x,y)*2.0/extent);
            float2 candidate=mv.SampleLevel(samp,location,0)/extent;
            float2 q;
            float cost=CandidateScore(uv,candidate,extent,q);
            // Prefer the original hypothesis when scores are indistinguishable.
            cost+=0.04+0.015*length((candidate-initial)*extent);
            if(cost<best){best=cost;chosen=q;}
        }
    }
    // If none of the hypotheses has valid history, do not smear the boundary.
    if(best>=1e6)chosen=uv;
    return src.SampleLevel(samp,chosen,0);
}
"""
def update_shader(s):
    anchor="float StaticWeight("
    assert s.count(anchor)==1, "missing StaticWeight shader anchor"
    s=s.replace(anchor,helper+"\n"+anchor,1)
    pattern=r"float4\s+c\s*=\s*src\.SampleLevel\(samp,\s*saturate\(suv\),\s*0\);"
    s,n=re.subn(pattern,"float4 c = CandidateGather(uv,duv);",s)
    assert n==1, "missing extrapolation sample anchor"
    return s
assets=Path("fg/justflow-original")
for name in ("warp-native-center.hlsl","warp-direct-cached.hlsl"):
    p=assets/name
    p.write_text(update_shader(p.read_text(encoding="utf-8")),encoding="utf-8")
p=Path("fg/source/v117_extrapolation.h")
s=p.read_text(encoding="utf-8")
for tag in ("JFCOMPUTE","JFDIRECT"):
    start='R"'+tag+'('
    end=')'+tag+'";'
    a=s.index(start)+len(start)
    b=s.index(end,a)
    s=s[:a]+update_shader(s[a:b])+s[b:]
p.write_text(s,encoding="utf-8")
# Preserve existing separate, default-off runtime checkbox, engine CLI bit,
# worker gating and real/generated LateWarp behavior.
p=Path("fg/source/main.cpp")
s=p.read_text(encoding="utf-8")
assert s.count('L"NVIDIA LateWarp"')==1
s=s.replace('L"NVIDIA LateWarp"','L"Mouse-driven (LateWarp)"',1)
assert 'bool v130WarpEnabled_=false;' in s
p.write_text(s,encoding="utf-8")
print("Independent 10-hypothesis NVOFA inverse gather applied to compute and direct paths; existing optional mouse LateWarp retained.")
