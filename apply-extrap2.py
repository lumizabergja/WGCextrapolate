from pathlib import Path
import re
p = Path("fg/source/v117_extrapolation.h")
s = p.read_text(encoding="utf-8")
matches = list(re.finditer(r'(static constexpr char shader\[\]=R"HLSL\()(.*?)(\)HLSL";)', s, re.S))
if len(matches) != 1:
    raise RuntimeError("Extrapolation shader anchor mismatch")
m = matches[0]
if "UltraLite: dedicated fixed-cost path" not in m.group(2):
    raise RuntimeError("Expected patched UltraLite shader")
shader = Path("extrap2-warp.hlsl").read_text(encoding="utf-8")
p.write_text(s[:m.start(2)] + "\n" + shader + s[m.end(2):], encoding="utf-8")
print("Extrap2 warp installed: original capture, pacing, UI and presenter untouched")
