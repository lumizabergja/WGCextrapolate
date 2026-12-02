from pathlib import Path
root=Path("fg/source")
main=root/"main.cpp"
s=main.read_text()
a=s.index("    HWND fw=CreateWindowW")
b=s.index("    CreateWindowW",a+6)
s=s[:a]+'    label(UltraNativeFrameWarp::FramelessRequested()?L"Scanout prediction (experimental)":L"NGX Frame Warp (experimental)",18,154,542,29);\n'+s[b:]
a=s.index("    nativeWarp_=SendDlgItemMessageW")
b=s.index("    if(nativeWarp_)",a)
s=s[:a]+"    nativeWarp_=multiplier_!=1;\n"+s[b:]
a=s.index("        // V117 owns every output")
b=s.index("        auto lastReport=",a)
s=s[:a]+'        if (d.v117Extrapolate) {\n#include "repeat-warp-loop.inl"\n        }\n'+s[b:]
s=s.replace("custom extrapolation -> DX12 presenter","NGX Frame Warp -> DX12 presenter")
main.write_text(s)
(root/"repeat-warp-loop.inl").write_bytes(Path("repeat-warp-loop.inl").read_bytes())
p=root/"pre_fg_warp.h"
p.write_text(p.read_text().replace("bool skipIdentityEvaluation{};", "bool registerSource{true};\n        bool skipIdentityEvaluation{};"))
p=root/"pre_fg_warp.cpp"
s=p.read_text()
a=s.index('    parameters_->Set("Latewarp.IsRenderedFrame",1u);')
b=s.index("    // This is the last",a)
s=s[:a]+"    if (f.registerSource) {\n"+''.join("    "+line for line in s[a:b].splitlines(True))+"    }\n"+s[b:]
p.write_text(s)

Path("fg/START-HERE.txt").write_bytes(Path("REFLEX2-EXPERIMENTAL.txt").read_bytes())
