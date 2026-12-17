from pathlib import Path
from shutil import copyfile
root=Path("unified-build/FG/Source")
before={name:(root/name).read_bytes() for name in ("capture.h","display.h","engine.h","present_loop.h","neural_clock.h","neural_loop.h","dx12_shared.h","mailbox.h")}
kernel=Path("futurenet-v4/native.cuh").read_text()
assert "mma.sync" not in kernel and "fp16pair" not in kernel
(root/"unified_v3.cuh").write_text(kernel,encoding="utf8",newline="\n")
copyfile("futurenet-v4/host.h",root/"unified_v3_host.h")
p=root/"compile_gpu.py";s=p.read_text();old="'uvCost','uvReduce','uvOffsets','uvFeatures','uvConv','uvConcat','uvProb','uvDense','uvWarp']";assert s.count(old)==1
p.write_text(s.replace(old,"'fnCopy','fnDown','fnFeatures','fnConv','fnMask','fnRender','fnCache','fnKeep','fnRenderCached']"),encoding="utf8",newline="\n")
for name,content in before.items():assert (root/name).read_bytes()==content,name
print("Capture, presenter, timing, asynchronous pipeline unchanged.")
