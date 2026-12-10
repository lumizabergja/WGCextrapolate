from pathlib import Path
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V6 GPU depth anchor: "+a[:140]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
(root/"jf_ai_depth.h").write_text(Path("jf_gpu_depth.h").read_text(encoding="utf-8"),encoding="utf-8")
p=root/"v130_protected_warp.h"
s=p.read_text(encoding="utf-8")
s=one(s,"""                const bool ai=aiDepth_.Apply(l,slot,native_.Depth(),captureTime,anchorX,anchorY);
                if(!ai){
                    Barrier(l,native_.Depth(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                    finalsDepth_.Run(l,geoIndex,&geo,workW_,workH_);
                    Barrier(l,native_.Depth(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
                }""","""                Barrier(l,native_.Depth(),npsr,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                finalsDepth_.Run(l,geoIndex,&geo,workW_,workH_);
                Barrier(l,native_.Depth(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
                aiDepth_.Apply(l,slot,native_.Depth(),captureTime,anchorX,anchorY,p.tanX,p.tanY,signal);""")
p.write_text(s,encoding="utf-8")
# Extract actual compiled shader text for CI validation.
import re
h=(root/"jf_ai_depth.h").read_text(encoding="utf-8")
for name,body in re.findall(r'char (prepShader|postShader)\[\]=R"HLSL\((.*?)\)HLSL";',h,re.S):
    Path("fg/justflow-original/v6-"+name+".hlsl").write_text(body,encoding="utf-8")
assert len(list(Path("fg/justflow-original").glob("v6-*.hlsl")))==2
print("V6 D3D12-bound DirectML input/output tensors, double buffered depth, conservative rotation reprojection and flow fallback; original FG and protection unchanged.")
