"""Keep the previous native AI runtime's trained motion head only.
No semantic protection, no fixed radius/feather or manual rectangles,
no temporal HUD classification. A binary zero-motion hypothesis is
the sole reason to copy a source pixel rather than extrapolate it.
"""
from pathlib import Path
import re
root=Path("fg/source");assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1,"motion-only anchor mismatch: "+a[:140]+f" ({s.count(a)})"
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
# Reuse the compiled, native-resolution motion expansion / weight cache.
# No neural inference, no per-class mask history on the GPU.
p=assets/"expand-protect-fused.hlsl";s=p.read_text(encoding="utf-8")
a=s.index("float StaticWeight(");b=s.index("[numthreads(16,8,1)]",a)
s=s[:a]+r'''
// Standing still must be supported by the latest two real images,
// not a screen region or object class. Ties go to observed flow.
// Deliberately conservative: avoid freezing a stationary camera's
// entire world when fresh mouse input begins.
bool Stationary(int2 pos,float2 motion){
    if(dot(motion,motion)<.5625)return false;
    const int2 limit=int2(w-1,h-1);
    const float2 px=1./float2(w,h);
    const float cur=gcur.Load(int3(pos,0));
    const float old=gprev.Load(int3(pos,0));
    if(abs(cur-old)>2.1/255.)return false;
    const int2 offsets[4]={int2(-1,0),int2(1,0),int2(0,-1),int2(0,1)};
    float same=0,warped=0,contrast=0;
    const float2 uv=(float2(pos)+.5)*px;
    warped=abs(gprev.SampleLevel(samp,uv+motion*px,0)-cur);
    same=abs(old-cur);
    [unroll]for(uint i=0;i<4;++i){
        const int2 q=clamp(pos+offsets[i],int2(0,0),limit);
        const float c=gcur.Load(int3(q,0));
        same+=abs(gprev.Load(int3(q,0))-c);
        warped+=abs(gprev.SampleLevel(samp,(float2(q)+.5+motion)*px,0)-c);
        contrast=max(contrast,abs(cur-c));
    }
    return contrast>=5./255. && warped>=12./255. && same<=.25*warped;
}
'''+s[b:]
s=sub(s," const float2 uv=(float2(id.xy)+.5)/float2(w,h);\n const float confidence=HudConfidence(int2(id.xy));\n hudOut[id.xy]=confidence;\n weightOut[id.xy]=StudentProtect(int2(id.xy),v)?1.:max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));",
      " hudOut[id.xy]=0;\n weightOut[id.xy]=Stationary(int2(id.xy),v)?1.:0.;")
# Retain the resource/root ABI, but delete the unused semantic code.
assert "StudentProtect(" not in s and "HudConfidence(" not in s and "StudentW0" not in s
p.write_text(s,encoding="utf-8")
fused=s

def shader(s):
    # Both active paths use the completed motion-only binary cache.
    # Remove the unreachable old history/classification implementation.
    if "float HudConfidence(" in s:
        a=s.index("float HudConfidence(");b=s.index("[numthreads(8, 8, 1)]",a)
        s=s[:a]+s[b:]
    if "float StaticWeight(" in s:
        a=s.index("float StaticWeight(")
        # In direct shader StaticWeight is the last function before PSDirect.
        # In compute shader it precedes CSMain, after removal of HudConfidence.
        b=s.index("[numthreads(8, 8, 1)]",a) if "[numthreads(8, 8, 1)]" in s[a:] else s.index("float4 PSDirect(",a)
        s=s[:a]+s[b:]
    # Compute code has a legacy non-cached branch; the fused flow pass
    # always generates weights before submission. Keep it harmless.
    if "const float confidence=HudConfidence(int2(id.xy));" in s:
        a=s.index("        const float confidence=HudConfidence(int2(id.xy));")
        b=s.index("        weightOut[id.xy]=ws;",a)
        s=s[:a]+"        hudOut[id.xy]=0;ws=0;\n"+s[b:]
    # Hard copies only: no blending of protection with generated world.
    s,n=re.subn(r'    \[branch\] if \(ws > 0\.001\)[^\n]*\n','',s)
    assert n==1
    # No radius/feather/manual rect behavior even if a stale INI is used.
    s,n=re.subn(r'    \[branch\] if \(radius > 0 && distancePx <= radius\)\s*(?:\{[^{}]*\}|return [^;]+;)\s*','',s)
    assert n==1
    s,n=re.subn(r'    \[branch\] if \(radius > 0 && feather > 0 && distancePx < radius \+ feather\)\s*c = lerp\([^;]+;\n','',s)
    assert n==1
    a=s.index("    [loop] for (uint i = 0; i < min(nrects, 64u); ++i)")
    b=s.index("\n    }",a)+len("\n    }")
    s=s[:a]+s[b:]
    # Source-footprint check uses the same static motion test, never
    # an old semantic HUD map. This avoids dragging a pinned texel.
    s=sub(s,"hold=max(hold,previousHud.Load(int3(clamp(a+int2(x,y),int2(0,0),limit),0)));",
      "hold=max(hold,cachedWeight.Load(int3(clamp(a+int2(x,y),int2(0,0),limit),0)));")
    s=sub(s,"                trust*=1-smoothstep(.35,.65,previousHud.Load(int3(id.xy,0)));","")
    assert "if(ws>=1.0)" in s
    assert "HudConfidence(" not in s and "StaticWeight(" not in s
    return s
# Replace in both the actual runtime's embedded shaders and FXC assets.
def extrap(s):
    a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
    # Small shader fits in a single raw literal, no extractor wrapper needed.
    s=s[:a]+fused+s[b:]
    for delim in ("JFCOMPUTE","JFDIRECT"):
        a=s.index('R"'+delim+'(')+len('R"'+delim+'(');b=s.index(')'+delim+'";',a)
        s=s[:a]+shader(s[a:b])+s[b:]
    return s
edit(root/"v117_extrapolation.h",extrap)
for name in ("warp-native-center.hlsl","warp-direct-cached.hlsl"):
    edit(assets/name,shader)
# Restore original shader extractor after eliminating oversized neural HLSL.
extractor=Path("fg/tests/extract_shaders.py")
original=extractor.with_name("extract_shaders_original.py")
assert original.exists()
extractor.unlink();original.rename(extractor)
# All manual rectangles are inactive, including configs copied from older builds.
edit(root/"main.cpp",lambda s:sub(s,"    jf::LoadRects(mouseIni);","    jf::rectCount=0;"))
# Motion output alone uses the six trained residual channels. Other heads
# are not invoked during gameplay. Keep the full reference inference for
# the preexisting numeric parity test, not in the production path.
p=root/"jf_student.h";s=p.read_text(encoding="utf-8")
a="inline std::array<float,16> Infer(const std::array<float,32>& f){"
b="template<unsigned Outputs=16> inline std::array<float,Outputs> Infer(const std::array<float,32>& f){"
s=sub(s,a,b)
s=sub(s,"    std::array<float,16> y{};\n    for(unsigned j=0;j<16;++j)","    std::array<float,Outputs> y{};\n    for(unsigned j=0;j<Outputs;++j)")
s=sub(s,"const auto z=student::Infer(f);","const auto z=student::Infer<6>(f);")
p.write_text(s,encoding="utf-8")
p=Path("fg/FrameWarp.ini");s=p.read_text(encoding="utf-8")
s=s.replace("; 1 CS2 (includes hands/gun), 2 League, 0 universal, -1 legacy predictor.","; Motion profile: 1 CS2, 2 League, 0 universal, -1 legacy motion.")
p.write_text(s,encoding="utf-8")
# Validate the exact active GPU shader inputs and removal of semantic masks.
assert len(fused)<8000
assert "Stationary(int2(id.xy),v)?1.:0." in fused
assert "hudOut[id.xy]=0" in fused
assert "Student" not in fused
print("Motion-only runtime: trained six motion channels, native static hypothesis, no semantic GPU model or manual protection, previous camera and pacing.")
