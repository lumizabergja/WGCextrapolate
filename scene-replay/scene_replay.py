"""Offline visible-pixel 3D scene renderer and causal extrapolator."""
import argparse, math
from pathlib import Path
import cv2
import numpy as np

class DepthEstimator:
    def __init__(self, device):
        import torch
        from transformers import AutoImageProcessor, AutoModelForDepthEstimation
        self.torch=torch
        self.device=torch.device(device)
        if self.device.type=='cuda' and not torch.cuda.is_available():
            raise RuntimeError('CUDA unavailable; choose --device cpu explicitly')
        name='depth-anything/Depth-Anything-V2-Small-hf'
        self.processor=AutoImageProcessor.from_pretrained(name)
        self.model=AutoModelForDepthEstimation.from_pretrained(name).to(self.device).eval()
    def __call__(self,bgr):
        t=self.torch
        inp=self.processor(images=cv2.cvtColor(bgr,cv2.COLOR_BGR2RGB),return_tensors='pt')
        inp={k:v.to(self.device) for k,v in inp.items()}
        with t.inference_mode():
            d=self.model(**inp).predicted_depth
            d=t.nn.functional.interpolate(d[:,None],size=bgr.shape[:2],mode='bilinear',align_corners=False)[0,0]
        d=d.float().cpu().numpy()
        if not np.isfinite(d).all(): raise RuntimeError('Non-finite model depth')
        lo,hi=np.percentile(d,[5,95])
        inverse=np.clip((d-lo)/max(hi-lo,1e-6),0,1)
        return (1./(.2+.8*inverse)).astype(np.float32)

def grid(h,w):
    yy,xx=np.indices((h,w),dtype=np.float32)
    return xx,yy

def estimate_motion(previous,current,max_pixels=32):
    p=cv2.cvtColor(previous,cv2.COLOR_BGR2GRAY)
    c=cv2.cvtColor(current,cv2.COLOR_BGR2GRAY)
    def flow(a,b):
        return cv2.calcOpticalFlowFarneback(a,b,None,.5,3,15,3,5,1.2,0)
    backward,forward=flow(c,p),flow(p,c)
    h,w=c.shape
    x,y=grid(h,w)
    qx,qy=x+backward[...,0],y+backward[...,1]
    paired=cv2.remap(forward,qx,qy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    old=cv2.remap(previous,qx,qy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    err=np.mean(np.abs(current.astype(np.float32)-old.astype(np.float32)),axis=2)
    valid=(qx>=0)&(qx<w-1)&(qy>=0)&(qy<h-1)
    valid&=(np.linalg.norm(backward+paired,axis=2)<1.5)&(err<25)&(np.linalg.norm(backward,axis=2)<max_pixels)
    if np.mean(err>40)>.55: valid[:]=False
    return np.where(valid[...,None],-backward,0).astype(np.float32)

class Scene:
    def __init__(self,color,depth,velocity,fov=90):
        self.color=color.copy()
        self.h,self.w=color.shape[:2]
        if depth.shape!=(self.h,self.w) or velocity.shape!=(self.h,self.w,2): raise ValueError('Geometry dimensions')
        if not np.isfinite(depth).all() or np.any(depth<=0) or not np.isfinite(velocity).all(): raise ValueError('Invalid geometry')
        self.z=depth.reshape(-1).astype(np.float32)
        self.f=(self.w/2)/math.tan(math.radians(fov)/2)
        self.cx=(self.w-1)/2; self.cy=(self.h-1)/2
        x,y=grid(self.h,self.w)
        self.x=(x.ravel()-self.cx)*self.z/self.f
        self.y=(y.ravel()-self.cy)*self.z/self.f
        self.v=velocity.reshape(-1,2)
    def render(self,horizon,yaw_deg=0.,pitch_deg=0.,translate_x=0.):
        h,w=self.h,self.w;z=self.z
        x=self.x+self.v[:,0]*horizon*z/self.f-translate_x
        y=self.y+self.v[:,1]*horizon*z/self.f
        cy,sy=math.cos(math.radians(yaw_deg)),math.sin(math.radians(yaw_deg))
        cp,sp=math.cos(math.radians(pitch_deg)),math.sin(math.radians(pitch_deg))
        x,z=cy*x-sy*z,sy*x+cy*z
        y,z=cp*y-sp*z,sp*y+cp*z
        safe=np.maximum(z,1e-5)
        px=np.rint(self.f*x/safe+self.cx).astype(np.int64)
        py=np.rint(self.f*y/safe+self.cy).astype(np.int64)
        ok=(z>1e-5)&(px>=0)&(px<w)&(py>=0)&(py<h)
        src=np.flatnonzero(ok);dst=py[src]*w+px[src]
        order=np.lexsort((src,z[src],dst));dst=dst[order];src=src[order]
        first=np.r_[True,dst[1:]!=dst[:-1]] if len(dst) else np.empty(0,dtype=bool)
        dst,src=dst[first],src[first]
        out=self.color.reshape(-1,3).copy()
        out[dst]=self.color.reshape(-1,3)[src]
        return out.reshape(h,w,3),1-len(dst)/(h*w)

def self_test():
    h,w=80,120
    rng=np.random.default_rng(4)
    img=rng.integers(0,256,(h,w,3),dtype=np.uint8)
    depth=np.full((h,w),3,np.float32);v=np.zeros((h,w,2),np.float32)
    scene=Scene(img,depth,v);a,holes=scene.render(0)
    assert np.array_equal(a,img) and holes==0
    v[...,0]=3
    scene=Scene(img,depth,v);a,holes=scene.render(1)
    assert np.array_equal(a[:,3:],img[:,:-3]) and abs(holes-3/w)<1e-6
    a,holes=scene.render(0,yaw_deg=5)
    assert a.shape==img.shape and not np.array_equal(a,img) and 0<=holes<=1
    d=depth.copy();d[:,:w//2]=1
    s=Scene(img,d,np.zeros_like(v));a,holes=s.render(0,translate_x=.1)
    assert a.shape==img.shape and 0<=holes<=1
    print('PASS: identity, causal motion, camera projection and relative-depth parallax smoke tests')

def process(args):
    if Path(args.input).resolve()==Path(args.output).resolve(): raise ValueError('Input and output must differ')
    cap=cv2.VideoCapture(args.input)
    if not cap.isOpened(): raise RuntimeError('Cannot open video')
    fps=cap.get(cv2.CAP_PROP_FPS)
    if not math.isfinite(fps) or fps<=0 or args.target<fps: raise ValueError('Valid constant source FPS and target >= source FPS required')
    estimator=DepthEstimator(args.device)
    ok,frame=cap.read()
    if not ok: raise RuntimeError('Empty video')
    w,h=frame.shape[1],frame.shape[0]
    if args.width and w>args.width:
        w=args.width;h=round(frame.shape[0]*w/frame.shape[1]);w-=w%2;h-=h%2
    writer=cv2.VideoWriter(args.output,cv2.VideoWriter_fourcc(*'mp4v'),args.target,(w,h))
    if not writer.isOpened(): raise RuntimeError('Cannot open output video')
    prev=None;n=0;tick=0;holes=[]
    try:
        while ok:
            color=cv2.resize(frame,(w,h),interpolation=cv2.INTER_AREA)
            z=estimator(color)
            motion=np.zeros((h,w,2),np.float32) if prev is None else estimate_motion(prev,color)
            scene=Scene(color,z,motion,args.fov)
            while tick/args.target < (n+1)/fps-1e-10:
                dt=max(0.,tick/args.target-n/fps)
                phase=min(dt*fps,1.) if not args.no_extrapolation else 0.
                out,missing=scene.render(phase,args.yaw*phase,0,args.translation*phase)
                writer.write(out);holes.append(missing);tick+=1
            prev=color;n+=1
            if n%30==0: print(f'{n} source frames; {tick} output frames',flush=True)
            if args.limit and n>=args.limit: break
            ok,frame=cap.read()
    finally:
        writer.release();cap.release()
    print(f'{n} source frames -> {tick} frames encoded at {args.target:g} FPS; mean uncovered pixels {np.mean(holes):.1%}. Offline output, not live FPS.')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--self-test',action='store_true')
    p.add_argument('--input');p.add_argument('--output',default='scene_replay.mp4')
    p.add_argument('--target',type=float,default=320);p.add_argument('--width',type=int,default=640)
    p.add_argument('--device',choices=['cuda','cpu'],default='cuda');p.add_argument('--fov',type=float,default=90)
    p.add_argument('--yaw',type=float,default=0);p.add_argument('--translation',type=float,default=0)
    p.add_argument('--no-extrapolation',action='store_true');p.add_argument('--limit',type=int,default=0)
    a=p.parse_args()
    if a.self_test: self_test();return
    if not a.input:p.error('--input or --self-test is required')
    if not 0<a.fov<180 or not math.isfinite(a.target) or a.target<=0 or a.width<0:p.error('Invalid options')
    process(a)
if __name__=='__main__': main()
