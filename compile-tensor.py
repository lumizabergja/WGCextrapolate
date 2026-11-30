# Compile the CUDA source to SM120 cubin without a GPU or a Toolkit installer.
import ctypes as C, hashlib, json, os, pathlib, re, shutil, urllib.request, zipfile
root=pathlib.Path.cwd()
base="https://developer.download.nvidia.com/compute/cuda/redist/"
def get(url,path):
    print("Download:",url,flush=True)
    with urllib.request.urlopen(url,timeout=90) as r, open(path,"wb") as f: shutil.copyfileobj(r,f)
manifest=root/"cuda-redist.json"
get(base+"redistrib_12.8.1.json",manifest)
data=json.loads(manifest.read_text())["cuda_nvrtc"]["windows-x86_64"]
archive=root/"nvrtc-redist.zip"
get(base+data["relative_path"],archive)
if hashlib.sha256(archive.read_bytes()).hexdigest()!=data["sha256"].lower():raise RuntimeError("NVRTC archive hash mismatch")
target=root/"nvrtc-redist"
with zipfile.ZipFile(archive) as z:z.extractall(target)
dll=next(p for p in target.rglob("nvrtc64_*.dll") if "builtins" not in p.name.lower())
dirs=[os.add_dll_directory(str(p)) for p in {dll.parent,*[x.parent for x in target.rglob("*.dll")]}]
lib=C.CDLL(str(dll))
P=C.c_void_p; I=C.c_int; S=C.c_char_p; Z=C.c_size_t
def bind(name,args):
    f=getattr(lib,name);f.argtypes=args;f.restype=I;return f
create=bind("nvrtcCreateProgram",[C.POINTER(P),S,S,I,C.POINTER(S),C.POINTER(S)])
compile=bind("nvrtcCompileProgram",[P,I,C.POINTER(S)])
logsize=bind("nvrtcGetProgramLogSize",[P,C.POINTER(Z)])
log=bind("nvrtcGetProgramLog",[P,P])
size=bind("nvrtcGetCUBINSize",[P,C.POINTER(Z)])
cubin=bind("nvrtcGetCUBIN",[P,P])
destroy=bind("nvrtcDestroyProgram",[C.POINTER(P)])
def check(r):
    if r:raise RuntimeError("NVRTC error "+str(r))
prog=P()
src=(root/"tensor_motion.cu").read_bytes()
check(create(C.byref(prog),src,b"tensor_motion.cu",0,None,None))
opts=(S*3)(b"--gpu-architecture=sm_120",b"--std=c++14",b"--use_fast_math")
result=compile(prog,len(opts),opts)
n=Z();check(logsize(prog,C.byref(n)));msg=C.create_string_buffer(n.value);check(log(prog,msg))
print(msg.value.decode(errors="replace"),flush=True);check(result)
check(size(prog,C.byref(n)));buf=C.create_string_buffer(n.value);check(cubin(prog,buf));check(destroy(C.byref(prog)))
binary=buf.raw
if binary[:4]!=b"\x7fELF":raise RuntimeError("Expected CUDA cubin ELF")
p=root/"fg/source/tensor_cubin.h"
with p.open("w") as f:
    f.write("#pragma once\nalignas(16) inline constexpr unsigned char kTensorCubin[]={\n")
    for i in range(0,len(binary),24):f.write(",".join(str(x) for x in binary[i:i+24])+",\n")
    f.write("};\n")
print("Embedded native SM120 cubin:",len(binary),"bytes",flush=True)
