# Compile the CUDA source to SM120 cubin without a GPU or a Toolkit installer.
import ctypes as C, hashlib, json, os, pathlib, subprocess, sys, traceback, zipfile
# Windows PowerShell treats native stderr as a terminating ErrorRecord.
# Keep the complete Python traceback on stdout and return a real nonzero exit code.
sys.stderr=sys.stdout
def report_error(kind, value, tb):
    traceback.print_exception(kind,value,tb,file=sys.stdout)
    sys.stdout.flush()
sys.excepthook=report_error
root=pathlib.Path.cwd()
base="https://developer.download.nvidia.com/compute/cuda/redist/"
def get(url,path):
    print("Download:",url,flush=True)
    tmp=path.with_suffix(path.suffix+".part")
    tmp.unlink(missing_ok=True)
    result=subprocess.run(["curl.exe","--fail","--location","--silent","--show-error",
        "--connect-timeout","30","--max-time","600","--retry","3","--retry-delay","3",
        "--retry-all-errors","--output",str(tmp),url],stdout=sys.stdout,stderr=subprocess.STDOUT)
    if result.returncode:raise RuntimeError(f"Download failed: curl exit {result.returncode}: {url}")
    tmp.replace(path)
    print("Downloaded:",path.name,path.stat().st_size,"bytes",flush=True)
def sha256_file(path):
    digest=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):digest.update(chunk)
    return digest.hexdigest()
manifest=root/"cuda-redist.json"
get(base+"redistrib_12.8.1.json",manifest)
data=json.loads(manifest.read_text())["cuda_nvrtc"]["windows-x86_64"]
archive=root/"nvrtc-redist.zip"
get(base+data["relative_path"],archive)
actual=sha256_file(archive)
expected=data["sha256"].lower()
print("NVRTC SHA256:",actual,"expected:",expected,flush=True)
if actual!=expected:raise RuntimeError("NVRTC archive hash mismatch")
print("Extracting verified CUDA NVRTC archive",flush=True)
target=root/"nvrtc-redist"
with zipfile.ZipFile(archive) as z:z.extractall(target)
# The archive includes .alt.dll files that must not be picked by a wildcard.
# Select only the canonical CUDA 12 NVRTC DLL and verify its PE architecture.
import struct
if C.sizeof(C.c_void_p)!=8:
    raise RuntimeError("SM120 compiler requires 64-bit Python; got "+str(C.sizeof(C.c_void_p)*8)+"-bit")
def pe_machine(path):
    with path.open("rb") as f:
        if f.read(2)!=b"MZ": return None
        f.seek(0x3c)
        offset=struct.unpack("<I",f.read(4))[0]
        f.seek(offset)
        if f.read(4)!=b"PE\0\0": return None
        return struct.unpack("<H",f.read(2))[0]
candidates=sorted(target.rglob("nvrtc64_120_0.dll"))
if len(candidates)!=1:
    raise RuntimeError("Expected exactly one canonical nvrtc64_120_0.dll; found "+repr([str(p) for p in candidates]))
dll=candidates[0]
machine=pe_machine(dll)
if machine!=0x8664:
    raise RuntimeError("Canonical NVRTC is not AMD64 PE: "+repr(machine))
print("Verified 64-bit Python and AMD64 NVRTC DLL:",dll.name,flush=True)
dll_dirs=sorted({dll.parent,*[x.parent for x in target.rglob("*.dll")]})
dirs=[os.add_dll_directory(str(p)) for p in dll_dirs]
os.environ["PATH"]=os.pathsep.join([*(str(p) for p in dll_dirs),os.environ.get("PATH","")])
print("Loading NVRTC:",dll,flush=True)
lib=C.CDLL(str(dll))
print("NVRTC loaded; compiling native sm_120",flush=True)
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
