"""Disable optional LateWarp in the experimental native protection build.
No post-protection reprojection can be allowed in this test."""
from pathlib import Path
p=Path("fg/source/main.cpp");s=p.read_text(encoding="utf-8")
a='v130WarpEnabled_=warp!=0;';b='v130WarpEnabled_=SendDlgItemMessageW(control_,IDC_JF_LATEWARP,BM_GETCHECK,0,0)==BST_CHECKED;'
assert s.count(a)==1 and s.count(b)==1
s=s.replace(a,'v130WarpEnabled_=false; // native protected pixels must remain unchanged')
s=s.replace(b,'v130WarpEnabled_=false;')
s=s.replace('L"NVIDIA LateWarp"','L"LateWarp disabled"')
s=s.replace('SendMessageW(late,BM_SETCHECK,v130WarpEnabled_?BST_CHECKED:BST_UNCHECKED,0);','SendMessageW(late,BM_SETCHECK,BST_UNCHECKED,0);EnableWindow(late,FALSE);')
s=s.replace('EnableWindow(GetDlgItem(control_, IDC_JF_LATEWARP),TRUE);','EnableWindow(GetDlgItem(control_, IDC_JF_LATEWARP),FALSE);')
p.write_text(s,encoding="utf-8")
