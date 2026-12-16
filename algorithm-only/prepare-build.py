from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(name,old,new):
    p=root/name
    s=p.read_text(encoding="utf-8")
    assert s.count(old)==1,(name,old)
    p.write_text(s.replace(old,new,1),encoding="utf-8")
# Ensure the recovered base starts in V1 global mode, not its later neural mode.
# Do not change the window layout, pacing or motion estimation.
edit("controls.inl","SendMessageW(neuralToggle,BM_SETCHECK,BST_CHECKED,0);","SendMessageW(neuralToggle,BM_SETCHECK,BST_UNCHECKED,0);")
# Verify the compiled image actually exports the two new CUDA kernels.
edit("compile_gpu.py","'nnNative','nnHud']","'nnNative','nnHud','advancedHistory','advancedPredict']")
