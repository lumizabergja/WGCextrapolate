from pathlib import Path
import hashlib, zipfile, shutil, re
root=Path("FG/Source")
archive=Path("FG-V1-Global1x1-R3-Async320-LiveLearning-Source.zip")
assert hashlib.sha256(archive.read_bytes()).hexdigest()=="18207f8b5738118895dd3d351dddf436b519a01176d8b209db6ebfe63db7b4db"
before={p.name:p.read_bytes() for p in root.iterdir() if p.is_file()}
def one(s,a,b):
    assert s.count(a)==1,(a,s.count(a))
    return s.replace(a,b)
def edit(name,a,b):
    p=root/name;p.write_text(one(p.read_text(),a,b),newline="\n")
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    source=z.read("Exact-Branch-Overlay/global_live.cuh").decode()
    (root/"round3_model.h").write_bytes(z.read("Exact-Branch-Overlay/round3_model.h"))
# Original detector exactly: no fit, transform, learning, or global-motion engine.
detector=source[source.index("constexpr int GM_W="):source.index("__device__ bool gmMask(")]
keep=re.search(r"__device__ unsigned char gmKeep\([^\n]+\}",source).group(0)
assert "gmFeatures(" in detector and "gmDetect(" in detector
detector=(detector+"\n"+keep).replace('__device__','NDEV').replace('extern "C" __global__','NK')
p=root/"neural.cuh";s=p.read_text()
a=s.index("NK void nnNativeScaled(");b=s.index("\n}",a)+2
native=s[a:b]
new=one(native,"NK void nnNativeScaled(","NK void nnNativeScaledR3(")
new=one(new,"float t,int endpoint){","float t,int endpoint,const unsigned char* r3mask){")
new=one(new," float keep=mask?",""" // Same binary source/destination rules as the original Round 3 gmWarp.
 int ax=int(nf(sx,0,W-1)),ay=int(nf(sy,0,H-1)),bx=nc(ax+1,W),by=nc(ay+1,H);
 if(gmKeep(r3mask,x,y,W,H)||gmKeep(r3mask,ax,ay,W,H)||gmKeep(r3mask,bx,ay,W,H)||gmKeep(r3mask,ax,by,W,H)||gmKeep(r3mask,bx,by,W,H)){
  dst[y*pitch+x]=here;return;
 }
 float keep=mask?""")
# Append while NDEV/NK are still defined; original inference is untouched.
s=s.rstrip()+"\n#ifndef CPU_TEST\n#define NDEV __device__\n#define NK extern \"C\" __global__\n#else\n#define NDEV\n#define NK\n#endif\n"+detector+"\n"+new+"\n#undef NK\n#undef NDEV\n"
p.write_text(s,newline="\n")
shutil.copyfile("r3_protection.h",root/"r3_protection.h")
shutil.copyfile("r3_protection_test.cpp",root/"r3_protection_test.cpp")
edit("flow.h","neural->init(module,stream,w,h,stride,pitch);","neural->init(module,stream,w,h,stride,pitch,mode);")
edit("neural.h",'#include "context_directions.h"','#include "context_directions.h"\n#ifndef CPU_TEST\n#include "r3_protection.h"\n#endif')
edit("neural.h","    CUdeviceptr adapter{};","    CUdeviceptr adapter{};\n#ifndef CPU_TEST\n    R3Protection r3Protection;\n#endif")
edit("neural.h","int row,int destPitch){","int row,int destPitch,int mode=1){")
edit("neural.h","        w=64;h=48;n=w*h;","        w=64;h=48;n=w*h;\n#ifndef CPU_TEST\n        r3Protection.init(module,stream,mode);\n#else\n        (void)mode;\n#endif")
edit("neural.h","        valid=std::min(3,valid+1);","""#ifndef CPU_TEST
        r3Protection.prepare(color,stride,W,H,continuous);
#endif
        valid=std::min(3,valid+1);""")
edit("neural.h","        int endpoint=cached?1:0;","""        int endpoint=cached?1:0;
#ifndef CPU_TEST
        if(r3Protection.enabled()){
            void* args[]={&color,&stride,&dest,&pitch,&W,&H,&frames[0],&finalImage,&disp,&flows[0],&mask,&w,&h,&t,&endpoint,&r3Protection.mask};
            check(cuLaunchKernel(r3Protection.scaled,(W*H+127)/128,1,1,128,1,1,0,output,args,nullptr));return;
        }
#endif""")
edit("compile_gpu.py","'nnNativeScaled','nnHud'","'nnNativeScaled','nnHud','gmFeatures','gmDetect','nnNativeScaledR3'")
for name,data in before.items():
    if name not in {"flow.h","neural.h","neural.cuh","compile_gpu.py"}:assert (root/name).read_bytes()==data,name
assert native in (root/"neural.cuh").read_text()
print("Exact R3 protection transplant: weights and classifier reused; old HUD, motion model and scheduler unchanged. CS2/LoL profiles enabled; generic profile unchanged.")
