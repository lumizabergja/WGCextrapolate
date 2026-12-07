from pathlib import Path
import re

p = Path("fg/source/main.cpp")
s = p.read_text(encoding="utf-8")
def replace(old, new):
    global s
    if s.count(old) != 1:
        raise RuntimeError("Missing unique source anchor: " + old)
    s = s.replace(old, new)

replace("bool v130WarpEnabled_=false;", "static constexpr bool v130WarpEnabled_=false;")
replace("v130WarpEnabled_=warp!=0;", "")
replace("v130WarpEnabled_=SendDlgItemMessageW(control_,IDC_JF_LATEWARP,BM_GETCHECK,0,0)==BST_CHECKED;", "")
start = s.index('    auto late=CreateWindowW(L"BUTTON",L"NVIDIA LateWarp"')
end = s.index("BST_UNCHECKED,0);", start) + len("BST_UNCHECKED,0);")
s = s[:start] + s[end:]
s = re.sub(r'EnableWindow\(GetDlgItem\(control_,\s*IDC_JF_LATEWARP\),\s*(?:TRUE|FALSE)\);', '', s)
if 'L"NVIDIA LateWarp"' in s or 'v130WarpEnabled_=warp' in s:
    raise RuntimeError("Native LateWarp still selectable")
p.write_text(s, encoding="utf-8")
