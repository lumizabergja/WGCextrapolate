"""Offline reference for external XPAR estimated depth. No injection or game access."""
import argparse
import json
from pathlib import Path
import time
import numpy as np

def fit_reference(disparity, near, far):
    if not (0 < near < far):
        raise ValueError("Require 0 < near < far")
    d=np.asarray(disparity,dtype=np.float32)
    if not np.isfinite(d).all():
        raise ValueError("Non-finite model output")
    lo,hi=map(float,np.percentile(d,[5,95]))
    if hi-lo<1e-6:
        raise ValueError("Cannot calibrate a constant disparity")
    # Relative disparity -> approximate inverse distance, not metric depth.
    scale=(1/near-1/far)/(hi-lo)
    return {"scale":scale,"offset":1/far-scale*lo,"near_scene":near,"far_scene":far}

def device_depth(disparity,cal,projection_near):
    if projection_near<=0 or projection_near>=cal["near_scene"]:
        raise ValueError("Projection near plane must be positive and closer than near_scene")
    inv=np.asarray(disparity,dtype=np.float32)*cal["scale"]+cal["offset"]
    if not np.isfinite(inv).all():
        raise ValueError("Non-finite depth")
    inv=np.clip(inv,1/cal["far_scene"],1/cal["near_scene"])
    # Infinite-far reversed-Z perspective: z_ndc = near_plane / view_z.
    return np.ascontiguousarray(projection_near*inv,dtype=np.float32)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--model",required=True,type=Path,help="smile-forge depth-anything-v2-small ONNX with pixels/disparity I/O")
    p.add_argument("--image",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--reference",required=True,type=Path,help="Persist across a scene; delete to recalibrate after a cut")
    p.add_argument("--short-side",type=int,default=196)
    p.add_argument("--near-scene",type=float,default=1.0)
    p.add_argument("--far-scene",type=float,default=80.0)
    p.add_argument("--projection-near",type=float,default=.1)
    args=p.parse_args()
    import cv2
    import onnxruntime as ort
    if args.short_side<14:raise ValueError("Input short side must be >=14")
    rgb=cv2.imread(str(args.image),cv2.IMREAD_COLOR)
    if rgb is None:raise ValueError("Unreadable image")
    h,w=rgb.shape[:2]
    scale=args.short_side/min(h,w)
    size=lambda x:max(14,round(x*scale/14)*14)
    iw,ih=size(w),size(h)
    rgb=cv2.cvtColor(rgb,cv2.COLOR_BGR2RGB).astype(np.float32)/255
    rgb=cv2.resize(rgb,(iw,ih),interpolation=cv2.INTER_CUBIC)
    x=np.ascontiguousarray(((rgb-np.array([.485,.456,.406],np.float32))/np.array([.229,.224,.225],np.float32)).transpose(2,0,1)[None])
    if "CUDAExecutionProvider" not in ort.get_available_providers():
        raise RuntimeError("CUDA EP not installed; no CPU-only mode")
    so=ort.SessionOptions()
    so.add_session_config_entry("session.disable_cpu_ep_fallback","1")
    sess=ort.InferenceSession(str(args.model),sess_options=so,providers=["CUDAExecutionProvider"])
    if sess.get_providers()[0]!="CUDAExecutionProvider":
        raise RuntimeError("CUDA EP initialization failed")
    if [i.name for i in sess.get_inputs()]!=["pixels"] or "disparity" not in [o.name for o in sess.get_outputs()]:
        raise ValueError("Unexpected model I/O; use the documented dynamic export")
    sess.run(["disparity"],{"pixels":x})
    t=time.perf_counter()
    disp=np.asarray(sess.run(["disparity"],{"pixels":x})[0],dtype=np.float32)
    elapsed=(time.perf_counter()-t)*1000
    if disp.shape!=(1,ih,iw):raise ValueError(f"Unexpected output shape {disp.shape}")
    disp=disp[0]
    if args.reference.exists():
        cal=json.loads(args.reference.read_text())
    else:
        cal=fit_reference(disp,args.near_scene,args.far_scene)
        args.reference.write_text(json.dumps(cal,indent=2))
    depth=device_depth(disp,cal,args.projection_near)
    args.out.mkdir(parents=True,exist_ok=True)
    np.save(args.out/"relative_disparity.npy",disp)
    np.save(args.out/"reversed_z.npy",depth)
    depth.tofile(args.out/"reversed_z.r32")
    (args.out/"metadata.json").write_text(json.dumps({"width":iw,"height":ih,"format":"DXGI_FORMAT_R32_FLOAT","depth_inverted":1,"projection_near":args.projection_near,"projection":"infinite-far reversed-Z","calibration":cal,"model_run_ms_including_host_io":elapsed,"estimated_not_metric":True},indent=2))
    print(f"Estimated depth: {iw}x{ih}, model run including host transfers {elapsed:.2f} ms")
if __name__=="__main__":main()
