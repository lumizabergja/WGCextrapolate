from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(name,old,new):
    p=root/name
    s=p.read_text(encoding="utf-8")
    assert s.count(old)==1,(name,old)
    p.write_text(s.replace(old,new,1),encoding="utf-8")
# Fixed 320 Hz for the V1 global path; do not change its capture or predictor.
p=root/"present_loop.h"
assert "flow.prepare(cap.color[current],continuous,delta);" in p.read_text(encoding="utf-8")
p.write_text(Path("algorithm-only/fixed320.h").read_text(encoding="utf-8"),encoding="utf-8")
edit("controls.inl","rate1000=(fallback||nn)?320000:int(hz*1000+.5);","rate1000=320000;")
edit("controls.inl","EnableWindow(neuralToggle,!active);","EnableWindow(neuralToggle,FALSE);")
edit("controls.inl","current.mode|(SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED?256:0)","current.mode")
print("Fixed 320 Hz scheduler installed; neural alternative locked off.")
