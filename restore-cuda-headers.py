"""Restore CUDA 12.9 headers, using NVIDIA's release manifest and SHA256.
No GPU, installer, or CUDA Toolkit environment variable is required on CI.
"""
import hashlib,json,pathlib,shutil,subprocess,sys,zipfile
sys.stderr=sys.stdout
root=pathlib.Path.cwd()
base="https://developer.download.nvidia.com/compute/cuda/redist/"
dest=root/"fg"/"cuda-headers"
dest.mkdir(parents=True,exist_ok=True)
def fetch(url,p):
    if p.exists(): p.unlink()
    subprocess.run(["curl.exe","--fail","--location","--silent","--show-error",
        "--connect-timeout","20","--max-time","600","--retry","2","--output",str(p),url],
        stdout=sys.stdout,stderr=subprocess.STDOUT,check=True)
def hashfile(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for data in iter(lambda:f.read(1024*1024),b""): h.update(data)
    return h.hexdigest()
manifest=root/"cuda-headers-manifest.json"
fetch(base+"redistrib_12.9.1.json",manifest)
m=json.loads(manifest.read_text(encoding="utf-8"))
for package in ("cuda_cudart","cuda_nvcc","cuda_cccl"):
    rec=m[package]["windows-x86_64"]
    path=root/(package+"-headers.zip")
    fetch(base+rec["relative_path"],path)
    if hashfile(path)!=rec["sha256"].lower(): raise RuntimeError(package+" SHA256 mismatch")
    with zipfile.ZipFile(path) as z:
        n=0
        for f in z.infolist():
            parts=pathlib.PurePosixPath(f.filename).parts
            if f.is_dir() or len(parts)<3 or parts[1]!="include":continue
            if ".." in parts:raise RuntimeError("Unsafe archive path")
            out=dest.joinpath(*parts[2:])
            out.parent.mkdir(parents=True,exist_ok=True)
            with z.open(f) as src,out.open("wb") as dst:shutil.copyfileobj(src,dst)
            n+=1
    if not n:raise RuntimeError(package+" has no include files")
    print(package,"verified;",n,"header files",flush=True)
    path.unlink()
for p in ("cuda_runtime_api.h","driver_types.h","crt/host_defines.h","cuda.h"):
    if not (dest/p).is_file():raise RuntimeError("Missing CUDA header "+p)
print("CUDA 12.9 SDK headers restored and verified",flush=True)
