import numpy as np, cv2, torch
from torch import nn
from torch.nn import functional as F
cv2.setNumThreads(1)

def warp(im,d):
    h,w=im.shape[-2:]
    yy,xx=torch.meshgrid(torch.linspace(-1,1,h,device=im.device,dtype=im.dtype),torch.linspace(-1,1,w,device=im.device,dtype=im.dtype),indexing='ij')
    q=torch.stack((xx,yy),-1)[None]+d.permute(0,2,3,1)*im.new_tensor([2/(w-1),2/(h-1)])
    return F.grid_sample(im,q,align_corners=True,padding_mode='border')

def resize_flow(f,size):
    h,w=size; sh,sw=f.shape[-2:]
    return F.interpolate(f,size,mode='bilinear',align_corners=False)*f.new_tensor([w/sw,h/sh])[None,:,None,None]

def features(a,b,c):
    w,h=240,136
    a,b,c=[cv2.resize(v,(w,h),interpolation=cv2.INTER_AREA) for v in (a,b,c)]
    gs=[cv2.cvtColor(v,cv2.COLOR_RGB2GRAY) for v in (a,b,c)]
    dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
    f=dis.calc(gs[2],gs[1],None); p=dis.calc(gs[1],gs[0],None); rev=dis.calc(gs[1],gs[2],None)
    grid=np.stack(np.meshgrid(np.arange(w,dtype=np.float32),np.arange(h,dtype=np.float32)),axis=-1)
    remap=lambda z:cv2.remap(z,grid+f,None,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    p=remap(p); cycle=np.linalg.norm(f+remap(rev),axis=2)
    raw=np.abs(c.astype(np.float32)-b.astype(np.float32)).mean(2)/255
    photo=np.abs(c.astype(np.float32)-remap(b).astype(np.float32)).mean(2)/255
    x=np.concatenate([c/255.,b/255.,a/255.,np.clip(f/8,-4,4),np.clip(p/8,-4,4),np.stack([np.clip(cycle/8,0,4),raw,photo],2)],2)
    return torch.from_numpy(x.transpose(2,0,1).copy()).float(),torch.from_numpy(f.transpose(2,0,1).copy()).float()

class Student(nn.Module):
    def __init__(self):
        super().__init__()
        self.net=nn.Sequential(nn.Conv2d(16,16,3,padding=1),nn.LeakyReLU(.1),nn.Conv2d(16,16,3,padding=1),nn.LeakyReLU(.1),nn.Conv2d(16,5,1))
        nn.init.zeros_(self.net[-1].weight);nn.init.zeros_(self.net[-1].bias)
    def estimate(self,x,f):
        z=self.net(x); v=f*(1+.5*torch.tanh(z[:,:1]))+2*torch.tanh(z[:,1:3]);acc=2*torch.tanh(z[:,3:5]);
        same=((x[:,:3]==x[:,3:6]) & (x[:,:3]==x[:,6:9])).flatten(1).all(1)[:,None,None,None]
        return torch.where(same,torch.zeros_like(v),v),torch.where(same,torch.zeros_like(acc),acc)
    def displacement(self,est,h):
        v,a=est;return v*h+a*h*h
    def place(self,c,est,h):
        if h==0:return c
        d=self.displacement(est,h)
        p=warp(c,resize_flow(d,c.shape[-2:])).clamp(0,1)
        return torch.where((d==0).flatten(1).all(1)[:,None,None,None],c,p)
    def forward(self,x,f,c,h=.5):return self.place(c,self.estimate(x,f),h)

def teacher_label(model,transforms,c,t,updates=8):
    # Training only: future-to-current backward correspondence, never passed to student input.
    a=F.interpolate(t,(192,320),mode='bilinear',align_corners=False)
    b=F.interpolate(c,(192,320),mode='bilinear',align_corners=False)
    with torch.no_grad():
        a1,b1=transforms(a,b); f=model(a1,b1,num_flow_updates=updates)[-1]
        r=model(b1,a1,num_flow_updates=updates)[-1]
        cycle=(f+warp(r,f)).norm(dim=1,keepdim=True)
        error=(a-warp(b,f)).abs().mean(1,keepdim=True)
        h,w=f.shape[-2:]; yy,xx=torch.meshgrid(torch.arange(h,device=f.device),torch.arange(w,device=f.device),indexing='ij')
        inside=(xx+f[:,0]>=0)&(xx+f[:,0]<=w-1)&(yy+f[:,1]>=0)&(yy+f[:,1]<=h-1)
        conf=torch.exp(-cycle/2-error*12)*inside[:,None]
        return resize_flow(f,(136,240)),F.interpolate(conf,(136,240),mode='bilinear',align_corners=False)

def objective(model,x,f,c,t,label,conf,h):
    est=model.estimate(x,f);d=model.displacement(est,h);p=model.place(c,est,h)
    active=(t-c).abs().mean(1,keepdim=True)>.02
    mae=((p-t).abs()*(1+2*active)).mean()
    grad=((p[:,:,:,1:]-p[:,:,:,:-1])-(t[:,:,:,1:]-t[:,:,:,:-1])).abs().mean()+((p[:,:,1:,:]-p[:,:,:-1,:])-(t[:,:,1:,:]-t[:,:,:-1,:])).abs().mean()
    avg=lambda z:F.avg_pool2d(z,5,1,2,count_include_pad=False)
    u,v=avg(p),avg(t);varp=avg(p*p)-u*u;vart=avg(t*t)-v*v;cov=avg(p*t)-u*v
    ss=((2*u*v+.0001)*(2*cov+.0009))/((u*u+v*v+.0001)*(varp+vart+.0009))
    dist=((d-label).abs()*conf).sum()/(2*conf.sum().clamp_min(1))
    return mae+.18*grad+.05*(1-ss.mean())+.008*dist,mae.detach(),dist.detach()
