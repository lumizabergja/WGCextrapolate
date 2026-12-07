"""Remove manual center protection and LateWarp controls from this trial.
The trained pixel masks are the protection mechanism. Legacy shader ABI
retains zero-valued center fields; no center radius/feather path can execute."""
from pathlib import Path
import re
p=Path("fg/source/main.cpp");s=p.read_text(encoding="utf-8")
def sub(a,b):
    global s
    assert s.count(a)==1,"native-only anchor mismatch: "+a[:120]
    s=s.replace(a,b,1)
sub('v130WarpEnabled_=warp!=0;','v130WarpEnabled_=false;')
sub('v130WarpEnabled_=SendDlgItemMessageW(control_,IDC_JF_LATEWARP,BM_GETCHECK,0,0)==BST_CHECKED;','v130WarpEnabled_=false;')
# Remove control creation, not just hide/disable controls.
s,n=re.subn(r'    auto late=CreateWindowW\(L"BUTTON",L"NVIDIA LateWarp".*?SendMessageW\(late,BM_SETCHECK,.*?;','',s,count=1,flags=re.S);assert n==1
s,n=re.subn(r'    label\(L"Native center radius \(px\)".*?SendMessageW\(feather,EM_SETLIMITTEXT,4,0\);','',s,count=1,flags=re.S);assert n==1
s,n=re.subn(r'        BOOL radiusOk=FALSE,featherOk=FALSE;.*?jf::centerRadius=radius;jf::centerFeather=feather;','',s,count=1,flags=re.S);assert n==1
s,n=re.subn(r'    jf::centerRadius=std::min<UINT>\(8192,GetPrivateProfileIntW\(L"ui",L"center_native_radius".*?;\s*jf::centerFeather=std::min<UINT>\(8192,GetPrivateProfileIntW\(L"ui",L"center_native_feather".*?;','    jf::centerRadius=0; jf::centerFeather=0;',s,count=1,flags=re.S);assert n==1
s=re.sub(r'EnableWindow\(GetDlgItem\(control_,\s*IDC_JF_(?:RADIUS|FEATHER|LATEWARP)\),\s*(?:TRUE|FALSE)\);','',s)
# Restore the layout space formerly occupied by manual protection controls.
for a,b in [('600, 466, nullptr, nullptr, instance_, nullptr);','600, 398, nullptr, nullptr, instance_, nullptr);'),('18,231,263,34,control_','18,163,263,34,control_'),('297,231,263,34,control_','297,163,263,34,control_'),('label(L"Status / error",18,279,542,24);','label(L"Status / error",18,211,542,24);'),('18,307,542,98,control_','18,239,542,98,control_')]:
    s=s.replace(a,b)
p.write_text(s,encoding="utf-8")
p=Path("fg/FrameWarp.ini");s=p.read_text(encoding="utf-8")
s=re.sub(r'(?m)^center_native_(?:radius|feather)=.*\n?','',s)
p.write_text(s,encoding="utf-8")
print("Removed LateWarp and manual native center UI/INI controls; trained masks only.")
