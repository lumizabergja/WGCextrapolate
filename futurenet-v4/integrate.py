from pathlib import Path
from shutil import copyfile
root=Path("unified-build/FG/Source")
before={name:(root/name).read_bytes() for name in ("capture.h","display.h","engine.h","present_loop.h","neural_clock.h","neural_loop.h","dx12_shared.h","mailbox.h")}
with (root/"unified_v3.cuh").open("a",encoding="utf8",newline="\n") as f:
 f.write("\n"+Path("futurenet-v4/native.cuh").read_text())
copyfile("futurenet-v4/host.h",root/"unified_v3_host.h")
p=root/"compile_gpu.py";s=p.read_text();old="'uvDense','uvWarp']";assert s.count(old)==1
p.write_text(s.replace(old,"'uvDense','uvWarp','fnCopy','fnDown','fnFeatures','fnConv','fnMask','fnRender','fnCache','fnKeep','fnRenderCached']"),encoding="utf8",newline="\n")
for name,content in before.items():assert (root/name).read_bytes()==content,name
print("Capture, presenter, timing, asynchronous pipeline unchanged.")
