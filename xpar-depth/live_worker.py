"""Persistent CUDA depth worker for FG external XPAR prototype."""
import argparse, ctypes as c, mmap, struct, traceback
from pathlib import Path
import numpy as np
from estimate_depth import fit_reference,device_depth

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--map",required=True)
    p.add_argument("--model",required=True)
    for name in ("width","height","depth-width","depth-height"):
        p.add_argument("--"+name,required=True,type=int)
    a=p.parse_args()
    import cv2
    import onnxruntime as ort
    w,h,dw,dh=a.width,a.height,a.depth_width,a.depth_height
    size=64+w*h*4+dw*dh*4
    k=c.WinDLL("kernel32",use_last_error=True)
    k.OpenEventW.argtypes=[c.c_ulong,c.c_int,c.c_wchar_p];k.OpenEventW.restype=c.c_void_p
    k.WaitForSingleObject.argtypes=[c.c_void_p,c.c_ulong];k.WaitForSingleObject.restype=c.c_ulong
    k.SetEvent.argtypes=[c.c_void_p];k.SetEvent.restype=c.c_int
    k.CloseHandle.argtypes=[c.c_void_p]
    request=k.OpenEventW(0x00100000,0,a.map+"_request")
    complete=k.OpenEventW(0x0002,0,a.map+"_complete")
    if not request or not complete:raise OSError(c.get_last_error(),"Cannot open depth events")
    try:
        with mmap.mmap(-1,size,tagname=a.map,access=mmap.ACCESS_WRITE) as mm:
            if struct.unpack_from("<4I",mm,0)!=(w,h,dw,dh):raise RuntimeError("Depth IPC layout mismatch")
            if "CUDAExecutionProvider" not in ort.get_available_providers():raise RuntimeError("CUDA EP unavailable")
            sess=ort.InferenceSession(a.model,providers=["CUDAExecutionProvider","CPUExecutionProvider"])
            if sess.get_providers()[0]!="CUDAExecutionProvider":raise RuntimeError("CUDA EP failed to initialize")
            if [x.name for x in sess.get_inputs()]!=["pixels"] or "disparity" not in [x.name for x in sess.get_outputs()]:raise ValueError("Expected dynamic pixels/disparity ONNX export")
            inp_type=sess.get_inputs()[0].type
            dtype=np.float16 if inp_type=="tensor(float16)" else np.float32
            if inp_type not in ("tensor(float16)","tensor(float)"):raise ValueError("Unsupported model input type")
            cal=None
            mean=np.array([.485,.456,.406],np.float32);std=np.array([.229,.224,.225],np.float32)
            while True:
                if k.WaitForSingleObject(request,0xffffffff)!=0:raise RuntimeError("Depth request wait failed")
                if struct.unpack_from("<I",mm,20)[0]:break
                try:
                    bgra=np.frombuffer(mm,dtype=np.uint8,count=w*h*4,offset=64).reshape(h,w,4).copy()
                    rgb=cv2.cvtColor(cv2.resize(bgra,(dw,dh),interpolation=cv2.INTER_AREA),cv2.COLOR_BGRA2RGB)
                    inp=np.ascontiguousarray(((rgb.astype(np.float32)/255-mean)/std).transpose(2,0,1)[None],dtype=dtype)
                    raw=np.asarray(sess.run(["disparity"],{"pixels":inp})[0],dtype=np.float32)
                    if raw.shape not in ((1,dh,dw),(1,1,dh,dw)):raise ValueError(f"Unexpected depth shape {raw.shape}")
                    raw=raw.reshape(dh,dw)
                    # XPAR CameraEstimator synthesizes near_plane=1, reversed Z.
                    # Absolute scale is unknown; retain fixed calibration rather than per-frame normalization.
                    if cal is None:cal=fit_reference(raw,2.,160.)
                    z=device_depth(raw,cal,1.)
                    mm[64+w*h*4:]=z.tobytes()
                    struct.pack_into("<I",mm,16,1)
                except Exception:
                    Path(a.model).with_suffix(".fg-xpar-error.txt").write_text(traceback.format_exc(),encoding="utf-8")
                    struct.pack_into("<I",mm,16,2)
                    k.SetEvent(complete)
                    raise
                if not k.SetEvent(complete):raise RuntimeError("Depth completion signal failed")
    finally:
        k.CloseHandle(request);k.CloseHandle(complete)
if __name__=="__main__":main()
