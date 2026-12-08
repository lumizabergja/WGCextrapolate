"""Persistent local DA3 worker for FG's opt-in quality-first live geometry mode.
The presenter sends the actual unwarped image (real or generated). This is
CUDA PyTorch, not TensorRT. Two adjacent admitted images share an estimated
scene scale. No game hooks, upload to a service, or synthetic flat depth."""
import sys, time, traceback
from pathlib import Path
import numpy as np
from PIL import Image

def atomic(path, data):
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)

def convert(pred,w,h):
    d=np.asarray(pred.depth,dtype=np.float32)
    e=np.asarray(pred.extrinsics,dtype=np.float32)
    k=np.asarray(pred.intrinsics,dtype=np.float32)
    if d.ndim!=3 or d.shape[0] not in (1,2) or e.shape!=(len(d),3,4) or k.shape!=(len(d),3,3):
        raise ValueError("DA3 depth/camera shape mismatch")
    if not np.isfinite(e).all() or not np.isfinite(k).all():raise ValueError("nonfinite DA3 camera")
    _,dh,dw=d.shape
    intr=k.copy()
    # DA3 upper_bound_resize does not crop; scale intrinsics to output.
    intr[:,0,:]*=w/dw;intr[:,1,:]*=h/dh
    f=intr[-1]
    fx,fy,cx,cy=f[0,0],f[1,1],f[0,2],f[1,2]
    if min(fx,fy)<=0:raise ValueError("invalid DA3 focal")
    z=np.asarray(Image.fromarray(d[-1]).resize((w,h),Image.Resampling.NEAREST),dtype=np.float32)
    valid=np.isfinite(z)&(z>1e-6)
    if valid.mean()<.5:raise ValueError("insufficient valid geometry")
    # Relative scene units: adapt the clipping planes to valid depth, not
    # invented metric world scale. D3D non-reversed depth.
    near=max(1e-6,float(np.percentile(z[valid],1))*.1)
    far=max(near*10,float(np.percentile(z[valid],99))*10)
    q=far/(far-near)
    safe=np.where(valid,z,far)
    ndc=np.where(valid,np.clip(q-near*q/safe,0,1),1).astype("<f4")
    yy,xx=np.mgrid[:h,:w].astype(np.float32)
    camera=np.stack(((xx-cx)*safe/fx,(yy-cy)*safe/fy,safe),axis=-1)
    # Actual reconstructed XYZ is used to project into the previous view.
    # This is camera-derived motion, not independently measured object flow.
    world=(camera-e[-1,:,3])@e[-1,:,:3]
    mv=np.zeros((h,w,2),dtype=np.float32)
    if len(d)>1:
        old=world@e[0,:,:3].T+e[0,:,3]
        zold=old[...,2]
        ok=valid&np.isfinite(old).all(axis=-1)&(zold>1e-6)
        denominator=np.where(ok,zold,1)
        u=intr[0,0,0]*old[...,0]/denominator+intr[0,0,2]
        v=intr[0,1,1]*old[...,1]/denominator+intr[0,1,2]
        mv[...,0]=np.where(ok,u-xx,0)
        mv[...,1]=np.where(ok,v-yy,0)
    # Experimental NGX pixel motion convention; camera y-down -> y-up.
    view=np.eye(4,dtype=np.float32)
    view[:3,:3]=e[-1,:,:3].T
    view[3,:3]=e[-1,:,3]
    view[:,1]*=-1
    projection=np.array([[2*fx/w,0,0,0],[0,2*fy/h,0,0],
        [2*(cx+.5)/w-1,1-2*(cy+.5)/h,q,1],[0,0,-near*q,0]],dtype="<f4")
    return ndc.tobytes(),np.nan_to_num(mv).clip(-65504,65504).astype("<f2").tobytes(),projection.tobytes()+view.astype("<f4").tobytes()

def main():
    import torch
    from depth_anything_3.api import DepthAnything3
    root=Path(sys.argv[1]);resolution=int(sys.argv[2])
    if not torch.cuda.is_available():raise RuntimeError("CUDA PyTorch unavailable")
    model=DepthAnything3.from_pretrained("depth-anything/DA3-LARGE-1.1").to(device="cuda").eval()
    atomic(root/"ready",b"DA3 ready")
    previous=None;seen=None
    while not (root/"stop").exists():
        req=root/"request.txt"
        if not req.exists():time.sleep(.002);continue
        tag,w,h=map(int,req.read_text().split())
        if tag==seen:time.sleep(.002);continue
        seen=tag
        raw=(root/"image.rgba").read_bytes()
        if len(raw)!=w*h*4:raise ValueError("input extent mismatch")
        current=np.frombuffer(raw,dtype=np.uint8).reshape(h,w,4)[...,:3].copy()
        images=[previous,current] if previous is not None and previous.shape==current.shape else [current]
        with torch.inference_mode():
            pred=model.inference(images,process_res=resolution,process_res_method="upper_bound_resize")
        depth,motion,matrices=convert(pred,w,h)
        atomic(root/"depth.f32",depth);atomic(root/"motion.f16x2",motion);atomic(root/"matrices.f32",matrices)
        previous=current
        atomic(root/"done.txt",str(tag).encode("ascii"))
if __name__=="__main__":
    try:main()
    except Exception:
        if len(sys.argv)>1:atomic(Path(sys.argv[1])/"error.txt",traceback.format_exc().encode("utf-8"))
        raise
