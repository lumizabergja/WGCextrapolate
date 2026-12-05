from pathlib import Path
import re
p=Path("fg/source/v117_extrapolation.h")
s=p.read_text(encoding="utf-8")
m=list(re.finditer(r'(static constexpr char shader\[\]=R"HLSL\()(.*?)(\)HLSL";)',s,re.S))
if len(m)!=1 or "UltraLite: dedicated fixed-cost path" not in m[0].group(2):
    raise RuntimeError("Expected patched UltraLite shader")
m=m[0]
s=s[:m.start(2)]+"\n"+Path("extrap4-warp.hlsl").read_text(encoding="utf-8")+s[m.end(2):]
def replace(a,b):
    global s
    if s.count(a)!=1:raise RuntimeError("Mesh anchor mismatch: "+a[:120])
    s=s.replace(a,b)
replace("priorScale,float(mw),float(mh),fastMode?1.0f:0.0f","priorScale,float(flowW_),float(flowH_),fastMode?1.0f:0.0f")
replace("list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);list->DrawInstanced(3,1,0,0);",
"""if(horizon<=0.00001f) {
            list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
            list->DrawInstanced(3,1,0,0);
        } else {
            constexpr UINT spacing=8;
            const UINT columns=(w_+spacing-1)/spacing,rows=(h_+spacing-1)/spacing;
            list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLESTRIP);
            list->DrawInstanced(2*(columns+1),rows,0,0);
        }""")
# Verify that vertex-stage sampling is supported by the original root and states.
for token in ["params[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL","sampler.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL","D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE","sampler.Filter=D3D12_FILTER_MIN_MAG_MIP_LINEAR","sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_CLAMP"]:
    if token not in s:raise RuntimeError("Missing mesh requirement: "+token)
p.write_text(s,encoding="utf-8")
print("Extrap4 installed: 8-pixel fixed mesh, vertex flow samples, single color sample in pixel shader")
