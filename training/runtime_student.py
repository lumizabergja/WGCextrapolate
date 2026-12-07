"""Runtime-first shared student. The packed 32-float row is the ABI.
Motion rows use existing compact-flow history; protection rows use two native
R8 luma surfaces and existing backward flow/temporal confidence. No RGB history.
The same two dense layers serve both tasks; 16-aligned matrices for FP16 MMA.
"""
import torch
from torch import nn
import numpy as np,cv2
IN=32; HIDDEN=16; OUT=16
def motion_rows(x,game):
    q=np.zeros((len(x),IN),np.float32)
    q[:,:16]=x[:,:16]/16.
    q[:,16:22]=x[:,16:22]
    q[:,22]=1.;q[:,24+game]=1.
    return q
def protection_rows(gray,flow,prior,origin,extent):
    a,b=gray[-2],gray[-1];h,w=b.shape
    yy,xx=np.mgrid[:h,:w].astype(np.float32)
    def shift(im,dx,dy):
        return im[np.clip(yy.astype(np.int32)+dy,0,h-1),np.clip(xx.astype(np.int32)+dx,0,w-1)]
    aligned=cv2.remap(a,xx+flow[...,0],yy+flow[...,1],cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    dif=np.abs(a-b)
    error=np.abs(aligned-b)
    offsets=((0,0),(-1,0),(1,0),(0,-1),(0,1))
    e0=sum(shift(dif,dx,dy) for dx,dy in offsets)/5
    ef=sum(shift(error,dx,dy) for dx,dy in offsets)/5
    dirs=[np.abs(shift(b,dx,dy)-b) for dx,dy in offsets[1:]]
    contrast=np.maximum.reduce(dirs)
    far=[np.abs(shift(b,dx,dy)-b) for dx,dy in ((-5,0),(5,0),(0,-5),(0,5))]
    motion=[shift(dif,dx,dy) for dx,dy in ((-5,0),(5,0),(0,-5),(0,5))]
    q=np.zeros((h,w,IN),np.float32)
    q[:,:,:22]=np.stack([b,a,dif,e0,ef,contrast,np.maximum.reduce(far),np.maximum.reduce(motion),
      np.clip(flow[...,0]/16,-4,4),np.clip(flow[...,1]/16,-4,4),prior,
      np.clip((.6*ef-e0)/(.4*ef+.0002),0,1),
      (xx+origin[0]+.5)/extent[0],(yy+origin[1]+.5)/extent[1],
      *dirs,*(shift(dif,dx,dy) for dx,dy in offsets[1:])],axis=-1)
    q[:,:,23]=1.
    return q
def confidence(a,b,prior):
    h,w=a.shape;yy,xx=np.mgrid[:h,:w]
    contrast=np.zeros_like(a);changed=np.zeros_like(a)
    for dx,dy in ((-5,0),(5,0),(0,-5),(0,5)):
        x=np.clip(xx+dx,0,w-1);y=np.clip(yy+dy,0,h-1)
        contrast=np.maximum(contrast,np.abs(b[y,x]-b))
        changed=np.maximum(changed,np.abs(b[y,x]-a[y,x]))
    return np.where(np.abs(a-b)>3/255.,0,np.where((contrast>.065)&(changed>.035),np.minimum(1,prior+.34),np.maximum(0,prior-.06))).astype(np.float32)
class Student(nn.Module):
    def __init__(self):
        super().__init__()
        self.net=nn.Sequential(nn.Linear(IN,HIDDEN),nn.SiLU(),nn.Linear(HIDDEN,OUT))
    def forward(self,x):return self.net(x)
# Output 0:6 = normalized cumulative local motion residual /16.
# Output 6:9 = background, reticle/cursor, HUD logits; 9:16 reserved.
# Game one-hot 24:27 = universal, CS2, LoL; task one-hot 22:24.
