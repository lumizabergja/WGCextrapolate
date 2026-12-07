"""Offline official DA3 Large 1.1 pair export for the existing SceneFlow tool.
Requires installed official depth-anything-3, CUDA PyTorch, numpy.
Not TensorRT, not real-time. Uses actual pretrained weights on user's GPU."""
import argparse
from pathlib import Path
import numpy as np
import torch
from depth_anything_3.api import DepthAnything3
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("previous");p.add_argument("current");p.add_argument("output")
    p.add_argument("--resolution",type=int,default=504)
    a=p.parse_args()
    if not torch.cuda.is_available():raise RuntimeError("CUDA unavailable")
    model=DepthAnything3.from_pretrained("depth-anything/DA3-LARGE-1.1").to(device="cuda").eval()
    with torch.inference_mode():
        pred=model.inference([a.previous,a.current],process_res=a.resolution)
    depth=np.asarray(pred.depth,dtype="<f4")
    if depth.ndim!=3 or depth.shape[0]!=2:raise RuntimeError("unexpected depth dimensions")
    _,h,w=depth.shape
    conf=np.asarray(pred.conf,dtype="<f4")
    ext=np.asarray(pred.extrinsics,dtype="<f4")
    intr=np.asarray(pred.intrinsics,dtype="<f4")
    rgb=np.asarray(pred.processed_images)
    if conf.shape!=depth.shape or ext.shape!=(2,3,4) or intr.shape!=(2,3,3) or rgb.shape!=(2,h,w,3) or rgb.dtype!=np.uint8:
        raise RuntimeError("DA3 output contract mismatch; refusing misaligned geometry")
    if not all(np.isfinite(v).all() for v in (depth,conf,ext,intr)):
        raise RuntimeError("nonfinite DA3 output")
    out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
    for name,value in (("depth",depth),("confidence",conf),("extrinsics",ext),("intrinsics",intr)):
        value.tofile(out/(name+".f32"))
    rgb.tofile(out/"rgb-pair.u8")
    (out/"extent.txt").write_text(f"{w} {h}\n")
    print(f'SceneFlow.exe {w} {h} "{out}" "{out/"rgb-pair.u8"}" generated 4 3')
if __name__=="__main__":main()
