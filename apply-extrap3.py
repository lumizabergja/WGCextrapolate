from pathlib import Path
import re
p=Path("fg/source/v117_extrapolation.h")
s=p.read_text(encoding="utf-8")
matches=list(re.finditer(r'(static constexpr char shader\[\]=R"HLSL\()(.*?)(\)HLSL";)',s,re.S))
if len(matches)!=1 or "UltraLite: dedicated fixed-cost path" not in matches[0].group(2):
    raise RuntimeError("Expected patched UltraLite shader")
m=matches[0]
s=s[:m.start(2)]+"\n"+Path("extrap3-warp.hlsl").read_text(encoding="utf-8")+s[m.end(2):]
# Set the sampler explicitly rather than relying on the original filter choice.
# The static sampler is copied into the root signature immediately afterwards.
anchor=re.search(r'(\brs\.NumStaticSamplers\s*=\s*1\s*;\s*rs\.pStaticSamplers\s*=\s*&sampler\s*;)',s)
if not anchor:
    raise RuntimeError("Static sampler root signature anchor missing")
s=s[:anchor.end()]+"\n        sampler.Filter=D3D12_FILTER_MIN_MAG_MIP_LINEAR;\n        sampler.AddressU=sampler.AddressV=sampler.AddressW=D3D12_TEXTURE_ADDRESS_MODE_CLAMP;\n"+s[anchor.end():]
p.write_text(s,encoding="utf-8")
print("Extrap3 installed: hardware linear/clamp flow and color sampling")
